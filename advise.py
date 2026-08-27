"""Recommend live iHerb products from a wellness shopping context via OpenRouter."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession

log = logging.getLogger(__name__)

_SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_PATH = _SCRIPT_DIR / "recommendations.json"

BASE = "https://www.iherb.com"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "deepseek/deepseek-v4-flash-0731"

DEFAULT_MAX_RECS = 5
MAX_RECS_CAP = 30
CANDIDATES_PER_REC = 3
MIN_CANDIDATES = 20
MAX_CANDIDATES_CAP = 60
HTTP_TIMEOUT = 45.0
LLM_TIMEOUT = 120.0
RANK_CANDIDATE_LIMIT = 50
IMPERSONATE = "safari17_0"

HEALTH_TOPICS: dict[str, str] = {
    "anti-aging-longevity": "Anti-Aging & Longevity",
    "arthritis": "Arthritis",
    "ayurvedic-herbs": "Ayurvedic Herbs",
    "bladder": "Bladder",
    "blood-sugar-balance": "Blood Sugar Balance",
    "bone-joint-cartilage": "Bone, Joint & Cartilage",
    "brain-cognitive": "Brain & Cognitive",
    "cardiovascular-support": "Cardiovascular Support",
    "childrens-health": "Children's Health",
    "colon": "Colon",
    "common-cold-flu": "Common Cold & Flu",
    "detox-cleanse": "Detox & Cleanse",
    "ears": "Ears",
    "energy": "Energy",
    "eye-vision": "Eye & Vision",
    "glp-1-support": "GLP-1 Support",
    "gut-health": "Gut Health",
    "hair-skin-nails": "Hair, Skin & Nails",
    "healthy-fats": "Healthy Fats",
    "healthy-snacking": "Healthy Snacking",
    "heart": "Heart",
    "high-protein": "High Protein",
    "hormonal-health": "Hormonal Health",
    "immune-support": "Immune Support",
    "mens-health": "Men's Health",
    "metabolism": "Metabolism",
    "mood-balance-anxiety": "Mood Balance & Anxiety",
    "muscle-recovery-supplements": "Muscle Recovery Supplements",
    "pain-relief": "Pain Relief",
    "respiratory-support": "Respiratory Support",
    "seasonal-allergies": "Seasonal Allergies",
    "sexual-health": "Sexual Health",
    "sleep": "Sleep",
    "stress-relief-formulas": "Stress Relief Formulas",
    "travel": "Travel",
    "urinary-tract": "Urinary Tract",
    "weight-management": "Weight Management",
    "womens-health": "Women's Health",
    "allergy-sinus-nasal-care": "Allergy, Sinus & Nasal Care",
}

IHERB_HEADERS = {
    "Accept-Language": "en-US,en;q=0.9",
    "Cookie": "ih-preference=store=0&country=US&language=en-US&currency=USD",
}

DEFAULT_DISCLAIMER = (
    "Not medical advice. Supplements and wellness products are not "
    "treatments; consult a qualified professional for health decisions."
)

PLAN_SYSTEM = """You help map a user's wellness shopping context to iHerb discovery queries.
You are NOT a doctor. Do not diagnose. Prefer general wellness / supplement categories.
Return ONLY valid JSON with this shape:
{
  "summary": "one short sentence restating the shopping goal",
  "queries": ["2-4 short iHerb search queries"],
  "topics": ["0-3 slugs from the allowed topic list"]
}
Rules:
- queries must be concrete product/search phrases (ingredients, benefits, form factors).
- topics must be chosen ONLY from the allowed slug list (or []).
- Prefer capsules/tablets/gummies language when the user mentions form preferences.
- Avoid prescription-drug framing; stay in supplements / natural products.
"""

RANK_SYSTEM = """You recommend iHerb products from a provided candidate list only.
You are NOT a doctor. This is shopping assistance, not medical advice.
Return ONLY valid JSON (one object, no markdown, no trailing text):
{
  "disclaimer": "short not-medical-advice sentence",
  "recommendations": [
    {
      "product_id": "from candidates",
      "rank": 1,
      "reason": "one short sentence why it fits",
      "match_score": 0-100,
      "cautions": "optional short caution or empty string"
    }
  ]
}
Rules:
- Recommend only product_id values that appear in candidates.
- Rank starting at 1. Return exactly the requested number when enough candidates exist.
- Keep reason to one short sentence. Prefer in-stock items and clearer fit.
- If candidates are a poor fit, still pick the best available and say so in reason/cautions.
"""


def parse_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    match = re.search(r"-?\d+", str(value).replace(",", ""))
    return int(match.group(0)) if match else None


def clamp(value: Any, default: int, cap: int) -> int:
    n = parse_int(value)
    if n is None or n < 1:
        return default
    return min(n, cap)


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def normalize_iherb_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    path = parsed.path or "/"
    return urlunparse(("https", "www.iherb.com", path, "", parsed.query, ""))


def extract_json_object(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    decoder = json.JSONDecoder()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    if start < 0:
        raise ValueError(f"LLM did not return JSON: {text[:300]}")
    try:
        data, _end = decoder.raw_decode(text[start:])
    except json.JSONDecodeError as error:
        raise ValueError(f"LLM JSON parse failed: {text[:400]}") from error
    if not isinstance(data, dict):
        raise ValueError("LLM JSON root must be an object")
    return data


def _load_dotenv() -> None:
    env_path = _SCRIPT_DIR / ".env"
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(env_path)


def _read_env_file_key(path: Path) -> str:
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == "OPENROUTER_API_KEY":
            return value.strip().strip('"').strip("'")
    return ""


def resolve_api_key(explicit_key: str) -> str:
    """Return the OpenRouter key without logging it."""
    _load_dotenv()
    key = (explicit_key or "").strip()
    if key:
        return key
    key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if key:
        return key
    return _read_env_file_key(Path.home() / ".hermes" / ".env")


async def openrouter_chat(
    *,
    api_key: str,
    model: str,
    system: str,
    user: str,
    temperature: float = 0.2,
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/dadhalfdev/skill-iherb-product-advisor",
        "X-Title": "iHerb Product Advisor",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
        response = await client.post(OPENROUTER_URL, headers=headers, json=payload)
        if response.status_code >= 400:
            raise RuntimeError(
                f"OpenRouter error {response.status_code}: {response.text[:500]}"
            )
        data = response.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError(f"Unexpected OpenRouter response: {data}") from error


def parse_listing_products(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    products: list[dict[str, Any]] = []
    seen: set[str] = set()
    for link in soup.select("a.product-link[data-product-id], a[data-product-id][href*='/pr/']"):
        pid = clean_text(link.get("data-product-id"))
        if not pid or pid in seen:
            continue
        seen.add(pid)
        name = clean_text(link.get("title") or link.get("aria-label"))
        if not name:
            continue
        price_raw = link.get("data-ga-discount-price") or link.get("data-ga-list-price")
        try:
            price = float(price_raw) if price_raw not in (None, "") else None
        except ValueError:
            price = None
        oos = str(link.get("data-ga-is-out-of-stock") or "").lower() == "true"
        products.append(
            {
                "id": pid,
                "part_number": clean_text(link.get("data-part-number")),
                "name": name,
                "brand": clean_text(link.get("data-ga-brand-name")),
                "price_usd": price,
                "url": normalize_iherb_url(link.get("href")),
                "in_stock": not oos,
            }
        )
    return products


async def fetch_iherb_html(session: AsyncSession, url: str) -> str:
    response = await session.get(url, headers=IHERB_HEADERS)
    if response.status_code >= 400:
        raise RuntimeError(f"iHerb HTTP {response.status_code} for {url}")
    return response.text


async def scrape_candidates(
    session: AsyncSession,
    *,
    queries: list[str],
    topics: list[str],
    max_candidates: int,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()

    async def absorb(batch: list[dict[str, Any]], source: str) -> None:
        for item in batch:
            pid = item.get("id")
            if not pid or pid in seen:
                continue
            seen.add(pid)
            collected.append({**item, "source_query": source})
            if len(collected) >= max_candidates:
                return

    for query in queries:
        if len(collected) >= max_candidates:
            break
        q = clean_text(query)
        if not q:
            continue
        url = f"{BASE}/search?kw={quote_plus(q)}"
        log.info("Fetching search: %s", url)
        try:
            html = await fetch_iherb_html(session, url)
            await absorb(parse_listing_products(html), f"search:{q}")
        except Exception as error:  # noqa: BLE001
            log.warning("Search fetch failed (%s): %s", q, error)
        await asyncio.sleep(0.6)

    for topic in topics:
        if len(collected) >= max_candidates:
            break
        if topic not in HEALTH_TOPICS:
            continue
        url = f"{BASE}/c/{topic}"
        log.info("Fetching topic: %s", url)
        try:
            html = await fetch_iherb_html(session, url)
            await absorb(parse_listing_products(html), f"topic:{topic}")
        except Exception as error:  # noqa: BLE001
            log.warning("Topic fetch failed (%s): %s", topic, error)
        await asyncio.sleep(0.6)

    return collected[:max_candidates]


async def plan_queries(
    *,
    api_key: str,
    model: str,
    context: str,
    preferences: str | None,
) -> dict[str, Any]:
    topic_lines = "\n".join(f"- {slug}: {title}" for slug, title in HEALTH_TOPICS.items())
    user = (
        f"User context:\n{context}\n\n"
        f"Extra preferences:\n{preferences or 'None'}\n\n"
        f"Allowed topic slugs:\n{topic_lines}"
    )
    raw = await openrouter_chat(
        api_key=api_key,
        model=model,
        system=PLAN_SYSTEM,
        user=user,
    )
    data = extract_json_object(raw)
    queries = [clean_text(q) for q in (data.get("queries") or []) if clean_text(q)]
    topics = [
        t
        for t in (data.get("topics") or [])
        if isinstance(t, str) and t in HEALTH_TOPICS
    ]
    if not queries and not topics:
        queries = [context[:80]]
    return {
        "summary": clean_text(data.get("summary")) or context[:160],
        "queries": queries[:4],
        "topics": topics[:3],
    }


async def _rank_products_once(
    *,
    api_key: str,
    model: str,
    context: str,
    preferences: str | None,
    candidates: list[dict[str, Any]],
    max_recommendations: int,
) -> dict[str, Any]:
    slim = [
        {
            "product_id": c["id"],
            "name": c.get("name"),
            "brand": c.get("brand"),
            "price_usd": c.get("price_usd"),
            "in_stock": c.get("in_stock"),
        }
        for c in candidates
    ]
    user = (
        f"User context:\n{context}\n\n"
        f"Extra preferences:\n{preferences or 'None'}\n\n"
        f"Return exactly {max_recommendations} recommendations when possible.\n"
        "Keep each reason to one short sentence.\n\n"
        f"Candidates JSON:\n{json.dumps(slim, ensure_ascii=False)}"
    )
    try:
        raw = await openrouter_chat(
            api_key=api_key,
            model=model,
            system=RANK_SYSTEM,
            user=user,
            temperature=0.2,
        )
        return extract_json_object(raw)
    except Exception as first_error:  # noqa: BLE001
        log.warning("Rank parse/call failed (%s); retrying once", first_error)
        raw = await openrouter_chat(
            api_key=api_key,
            model=model,
            system=RANK_SYSTEM,
            user=user + "\n\nIMPORTANT: Reply with a single JSON object only. No markdown.",
            temperature=0.1,
        )
        return extract_json_object(raw)


async def rank_products(
    *,
    api_key: str,
    model: str,
    context: str,
    preferences: str | None,
    candidates: list[dict[str, Any]],
    max_recommendations: int,
) -> dict[str, Any]:
    rank_pool = candidates[: min(RANK_CANDIDATE_LIMIT, len(candidates))]
    log.info(
        "Ranking %s recommendations from %s candidates",
        max_recommendations,
        len(rank_pool),
    )
    return await _rank_products_once(
        api_key=api_key,
        model=model,
        context=context,
        preferences=preferences,
        candidates=rank_pool,
        max_recommendations=max_recommendations,
    )


def assemble_recommendations(
    ranking: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id = {c["id"]: c for c in candidates}
    recommendations: list[dict[str, Any]] = []
    for rec in ranking.get("recommendations") or []:
        pid = str(rec.get("product_id") or "")
        product = by_id.get(pid)
        if not product:
            continue
        recommendations.append(
            {
                "rank": parse_int(rec.get("rank")) or len(recommendations) + 1,
                "match_score": parse_int(rec.get("match_score")),
                "reason": clean_text(rec.get("reason")),
                "cautions": clean_text(rec.get("cautions")) or None,
                "product_id": product["id"],
                "part_number": product.get("part_number"),
                "name": product.get("name"),
                "brand": product.get("brand"),
                "price_usd": product.get("price_usd"),
                "url": product.get("url"),
                "in_stock": product.get("in_stock"),
                "source_query": product.get("source_query"),
                "type": "recommendation",
            }
        )
    recommendations.sort(key=lambda item: item.get("rank") or 999)
    return recommendations


async def advise(options: dict[str, Any]) -> dict[str, Any]:
    context = options["context"]
    preferences = options.get("preferences")
    api_key = options["api_key"]
    model = options["model"]
    max_items = options["max_items"]
    max_candidates = min(
        MAX_CANDIDATES_CAP,
        max(MIN_CANDIDATES, max_items * CANDIDATES_PER_REC),
    )

    log.info("Planning product search (%s recommendations)", max_items)
    plan = await plan_queries(
        api_key=api_key,
        model=model,
        context=context,
        preferences=preferences,
    )
    log.info(
        "Plan summary=%r queries=%s topics=%s",
        plan["summary"],
        plan["queries"],
        plan["topics"],
    )

    session_kwargs: dict[str, Any] = {
        "impersonate": IMPERSONATE,
        "timeout": HTTP_TIMEOUT,
        "allow_redirects": True,
    }
    proxy = (os.environ.get("IHERB_PROXY") or "").strip()
    if proxy:
        session_kwargs["proxy"] = proxy

    async with AsyncSession(**session_kwargs) as session:
        candidates = await scrape_candidates(
            session,
            queries=plan["queries"],
            topics=plan["topics"],
            max_candidates=max_candidates,
        )

    if not candidates:
        raise RuntimeError(
            "No iHerb products found for the planned queries/topics. "
            "Try a broader context."
        )

    log.info("Ranking %s candidates", len(candidates))
    ranking = await rank_products(
        api_key=api_key,
        model=model,
        context=context,
        preferences=preferences,
        candidates=candidates,
        max_recommendations=max_items,
    )
    recommendations = assemble_recommendations(ranking, candidates)

    return {
        "type": "run_meta",
        "context": context,
        "preferences": preferences,
        "summary": plan["summary"],
        "planned_queries": plan["queries"],
        "planned_topics": [
            {"slug": topic, "title": HEALTH_TOPICS.get(topic)} for topic in plan["topics"]
        ],
        "candidates_count": len(candidates),
        "recommendations_count": len(recommendations),
        "disclaimer": clean_text(ranking.get("disclaimer")) or DEFAULT_DISCLAIMER,
        "recommendations": recommendations,
    }


def load_config(config_path: Path) -> dict:
    with open(config_path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a JSON object: {config_path}")
    return data


def _pick(mapping: dict, *keys, default=None):
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return default


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Recommend live iHerb products from a wellness shopping context. "
            "Uses OpenRouter to plan searches and rank real listings. "
            "Not medical advice."
        ),
    )
    parser.add_argument(
        "context",
        nargs="?",
        help='Wellness shopping need (e.g. "sinus pressure, vegan capsules under $30")',
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="JSON file with context, preferences, max_items",
    )
    parser.add_argument("--preferences", default=None, help="Optional extra constraints")
    parser.add_argument(
        "--max-items",
        type=int,
        default=None,
        help="How many recommendations to return (1–30, default: 5)",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"OpenRouter model slug (default: {DEFAULT_MODEL})",
    )
    parser.add_argument("--api-key", default=None, help="OpenRouter API key (prefer env vars)")
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help=f"JSON output path (default: {DEFAULT_OUTPUT_PATH.name})",
    )
    parser.add_argument("--verbose", "-v", action="store_true")
    return parser


def resolve_options(args: argparse.Namespace) -> dict:
    config = {}
    if args.config is not None:
        config_path = args.config.expanduser().resolve()
        if not config_path.is_file():
            raise SystemExit(f"Config file not found: {config_path}")
        config = load_config(config_path)

    context = clean_text(args.context or _pick(config, "context", "query"))
    if not context:
        context = clean_text(os.environ.get("IHERB_CONTEXT"))
    if not context:
        raise SystemExit(
            "Provide a context as a positional argument, in --config, "
            "or via IHERB_CONTEXT. "
            "If you do not want an OpenRouter key, run the hosted actor via the Apify MCP."
        )

    max_items = clamp(
        args.max_items if args.max_items is not None else _pick(config, "max_items", "max_recommendations"),
        DEFAULT_MAX_RECS,
        MAX_RECS_CAP,
    )
    output = args.output
    if output is None:
        configured = _pick(config, "output")
        output = Path(configured) if configured else DEFAULT_OUTPUT_PATH

    api_key = resolve_api_key(
        args.api_key or _pick(config, "apiKey", "openrouterApiKey", default="")
    )
    if not api_key:
        raise SystemExit(
            "OPENROUTER_API_KEY is required for this local skill. "
            "Set it in the environment (never commit it). "
            "If you do not want to bring an API key, connect the hosted actor "
            "via the Apify MCP: https://www.apify.com/dadhalfdev/iherb-product-advisor"
        )

    return {
        "context": context,
        "preferences": clean_text(args.preferences or _pick(config, "preferences")),
        "max_items": max_items,
        "model": args.model or _pick(config, "model", default="") or DEFAULT_MODEL,
        "api_key": api_key,
        "output": Path(output).expanduser().resolve(),
    }


def write_output(payload: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


async def async_main(options: dict) -> None:
    payload = await advise(options)
    write_output(payload, options["output"])
    count = payload["recommendations_count"]
    print(f"Saved {count} recommendations to {options['output']}")
    print(payload["disclaimer"])


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    options = resolve_options(args)
    asyncio.run(async_main(options))


if __name__ == "__main__":
    main()
