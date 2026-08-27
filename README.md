# 🌿 iHerb Product Advisor

> Turn a short wellness brief into **ranked live iHerb picks** — with reasons. Bring your own OpenRouter key, or skip it and run the hosted actor through the Apify MCP. ✨

Give AI agents and automation harnesses a simple way to shop iHerb from plain language. Describe the need (budget, capsules vs gummies, brands to avoid), and the skill returns a shortlist of **real listings** with why each one fits.

**Not medical advice.** Supplements are not treatments.

---

## 🤖 Perfect for

- **Shoppers:** Turn “sinus season, vegan capsules under $30” into concrete product links.
- **Health-tech / apps:** Offer grounded iHerb suggestions from user context.
- **AI agents:** One structured input → ranked products with reasons.
- **Workflows:** Pipe recommendations into n8n, Make, LangChain, CrewAI, or a RAG store.

---

## 🚀 What it does

1. 🧠 Reads your wellness **context** (and optional preferences)
2. 🔍 Plans iHerb search queries and Health Topic categories
3. 🛒 Scrapes **live** iHerb listings (real SKUs, not invented products)
4. 🎯 Ranks a shortlist with a match score, reason, and cautions
5. 💾 Writes JSON your agent can summarize, store, or pass onward

---

## 🧠 What the skill gives

- 🛒 **Live catalog:** Picks come from iHerb search and Health Topic pages.
- 🎯 **Preferences-aware:** Budget, form factor, brand likes/dislikes, avoid-lists.
- 🧾 **Reasons, not dumps:** Each row has `reason`, `match_score`, and optional `cautions`.
- ⚠️ **Safety framing:** Built-in disclaimer on every run.
- 💾 **Structured JSON:** Easy to parse in Cursor, Hermes, MCP harnesses, LangChain, CrewAI, or custom scripts.

---

## 📦 What's inside the data?

For every recommendation you get:

- **Fit:** `rank`, `match_score`, `reason`, `cautions`
- **Product:** `product_id`, `part_number`, `name`, `brand`, `price_usd`, `url`, `in_stock`
- **Provenance:** `source_query` (which search or topic found it)

The file also includes planned queries, topic slugs, candidate counts, and the disclaimer.

---

## 🔑 Credentials

Set **one** environment variable. Never commit it, never paste it into chat.

| Variable | When to use | Default model |
|----------|-------------|---------------|
| `OPENROUTER_API_KEY` | Local runs of `advise.py` | `deepseek/deepseek-v4-flash-0731` |

Copy `.env.example` to `.env` and fill in the key.

Don't want to bring an API key? Skip this local script and run the hosted actor through the **Apify MCP** (section below).

---

## 🧰 Prerequisites

- Python 3.x
- Dependencies from `requirements.txt`:

```bash
pip install -r requirements.txt
```

> Installs: `httpx`, `curl_cffi`, `beautifulsoup4`, `lxml`, `python-dotenv`

---

## 🖥️ Install

Clone the repo into your Hermes skills folder (or any directory you like):

```bash
mkdir -p ~/.hermes/skills/shopping
git clone https://github.com/dadhalfdev/skill-iherb-product-advisor.git \
  ~/.hermes/skills/shopping/iherb-product-advisor
```

---

## ▶️ Run

```bash
cd ~/.hermes/skills/shopping/iherb-product-advisor
python advise.py "Seasonal allergy sinus pressure; prefer vegan capsules under $30"
```

With preferences:

```bash
python advise.py "Seasonal allergy sinus pressure" \
  --preferences "Avoid melatonin; vegan capsules under $30" \
  --max-items 5 \
  --output recommendations.json
```

From a config file (same field names as the Apify actor):

```bash
python advise.py --config input.example.json
```

---

## 🎨 What you can control

- 📝 **Context** — the wellness shopping need (required)
- 🎯 **Preferences** — budget, form, brands, ingredients to avoid
- 🔢 **Max items** — how many recommendations to return (1–30)
- 🧠 **Model** — any OpenRouter chat model slug
- 💾 **Output path** — where to write the JSON

The full flag list lives in `SKILL.md`.

---

## ✅ Verify it worked

Open `recommendations.json`: you should see a `disclaimer` plus a `recommendations` array of live iHerb URLs. Each `product_id` should match the ID in the URL.

(Want the nerdy check? Confirm `planned_queries` look like real search phrases and every `url` starts with `https://www.iherb.com/pr/`. More in `SKILL.md`.)

---

## ☁️ Hosted Apify / MCP Option

This local skill does **not** require Apify, but it does need an OpenRouter API key. If you want iHerb recommendations **without your own LLM key** — or you prefer hosted runs, scheduling, cloud storage, or MCP tool access — run the hosted actor through the **Apify MCP**:

👉 [www.apify.com/dadhalfdev/iherb-product-advisor](https://www.apify.com/dadhalfdev/iherb-product-advisor)

For MCP harnesses, connect the Apify actor as a tool and pass the same core input fields: `context`, `preferences`, and `max_items`.

---

## 🤔 Stuck?

- `OPENROUTER_API_KEY is required` → set the env var, or use the Apify MCP path above.
- Zero products found → try a broader context, or iHerb markup may have changed (`SKILL.md`).
- OpenRouter 401 → the key is missing or invalid. Do not paste it into chat.

---

## 🗂️ File layout

```
skill-iherb-product-advisor/
├── advise.py             # Main script
├── input.example.json    # Sample config (no secrets)
├── .env.example          # Key placeholder only
├── requirements.txt      # Python dependencies
├── SKILL.md              # Agent instructions
├── LICENSE               # MIT
└── README.md             # This file ✨
```

---

## 📄 License

MIT.

---

Happy (careful) shopping! 🌿✨
