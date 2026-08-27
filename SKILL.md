---
name: iherb-product-advisor
description: >-
  Recommends live iHerb products from a wellness shopping context using
  skill-iherb-product-advisor/advise.py, OpenRouter, and iHerb search/topic
  listings. Use when the user wants iHerb picks, supplement shopping help,
  ranked product recommendations with reasons, or to run advise.py.
disable-model-invocation: true
version: 1.0.0
license: MIT
---

# Recommend iHerb products from a wellness context

## What runs

From the repository root (or any working directory), execute `advise.py` in `skill-iherb-product-advisor/`. The script sends the user's shopping context to OpenRouter (plan search queries + Health Topic slugs), scrapes live iHerb listings, ranks a shortlist from those candidates only, and writes JSON.

**Not medical advice.** Do not present results as a diagnosis, treatment, or prescription.

## Prerequisites

- Python 3.x with dependencies from `skill-iherb-product-advisor/requirements.txt` (`httpx`, `curl_cffi`, `beautifulsoup4`, `lxml`, `python-dotenv`).

## Credentials (required for the local script)

Set `OPENROUTER_API_KEY` before running. Never commit the value, never echo it in chat, never paste it into SKILL.md or config files that get committed.

| Variable | Provider | Default model |
|----------|----------|----------------|
| `OPENROUTER_API_KEY` | [OpenRouter](https://openrouter.ai/) | `deepseek/deepseek-v4-flash-0731` |

`--api-key` works but env vars are preferred. `--model` overrides the default.

If the user does **not** want to provide an API key, do not run this local script. Connect the hosted Apify actor via the **Apify MCP** and pass the same core fields (`context`, `preferences`, `max_items`): [apify.com/dadhalfdev/iherb-product-advisor](https://www.apify.com/dadhalfdev/iherb-product-advisor).

## Input

Provide a **context** (plain-language wellness shopping need).

| Source | Example |
|--------|---------|
| Positional argument | `"Seasonal allergy sinus pressure; prefer vegan capsules under $30"` |
| `--config` JSON file | see `input.example.json` |
| Environment variable | `IHERB_CONTEXT` |

Config JSON accepts the same field names as the Apify actor. CLI flags override the config file.

### Options

| Flag / field | Default | Notes |
|--------------|---------|-------|
| `--preferences` / `preferences` | unset | Budget, form, brand likes/dislikes, avoid-lists |
| `--max-items` / `max_items` | `5` | Integer 1–30 |
| `--model` / `model` | `deepseek/deepseek-v4-flash-0731` | OpenRouter chat model slug |
| `--output` / `-o` / `output` | `recommendations.json` | JSON output path |
| `--verbose` / `-v` | off | Debug logging |

## Command

```bash
cd /path/to/automation/skill-iherb-product-advisor
python advise.py "Seasonal allergy sinus pressure; prefer vegan capsules under $30"
```

With options:

```bash
python advise.py "Seasonal allergy sinus pressure" \
  --preferences "Avoid melatonin; vegan capsules under $30" \
  --max-items 5 \
  --output recommendations.json
```

From repo root:

```bash
python skill-iherb-product-advisor/advise.py --config skill-iherb-product-advisor/input.example.json
```

Using a config file (CLI flags override config values when both are set):

```bash
python advise.py --config input.example.json
```

## Output

JSON object at the chosen `--output` path:

- **Run meta:** `context`, `preferences`, `summary`, `planned_queries`, `planned_topics`, `candidates_count`, `recommendations_count`, `disclaimer`
- **Recommendations:** `rank`, `match_score`, `reason`, `cautions`, `product_id`, `part_number`, `name`, `brand`, `price_usd`, `url`, `in_stock`, `source_query`

After a successful run the script prints: `Saved N recommendations to /path/to/recommendations.json` plus the disclaimer.

## Agent checklist

- [ ] Confirm the shopping context with the user when it is vague.
- [ ] If the user has no OpenRouter key, offer the hosted actor through the Apify MCP instead of this script. Otherwise ensure `OPENROUTER_API_KEY` is set (do not paste secrets into chat, rules, or commits).
- [ ] Pick `--preferences` and `--max-items` from the user request or use defaults.
- [ ] Write output to the path the user asked for; otherwise default `recommendations.json` next to `advise.py`.
- [ ] Always include the disclaimer: this is shopping assistance, not medical advice.
- [ ] Treat the run as **live iHerb scraping + two LLM calls** — it may take a minute.

## Fragility

iHerb listing markup can change (`a.product-link[data-product-id]`). If extraction returns zero products, inspect `parse_listing_products` in `advise.py` against the current search/topic HTML. Some regions may block requests; optional `IHERB_PROXY` can be set if needed.
