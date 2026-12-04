# LeadPilot

An automation that finds potential clients **on its own, with no manual work**: every night it discovers Ukrainian beauty salons, checks their websites, scores them with AI and sends the best leads to Telegram in the morning — with a ready-to-send first message.

> Test assignment: *"Pick any industry and build an automation that finds potential leads or clients without manual intervention."*

## The idea

**Industry:** AI automation. The product being sold is an **AI receptionist for beauty salons** — it answers clients in Instagram / Telegram / Viber 24/7, books appointments and sends reminders.

**Who needs it:** salons whose website has **no online booking and no chat** — clients can only call or DM, and someone has to answer.

**Where leads come from:** OpenStreetMap (Overpass API) — free, no API key, and the data may be stored.

## How it works

```mermaid
flowchart LR
    N8N[n8n<br/>schedule] -->|08:00| D[/discover<br/>OpenStreetMap/]
    D --> C[/check-sites<br/>salon websites/]
    C --> Q[/qualify<br/>Gemini AI/]
    N8N -->|09:00| G[/digest/]
    Q --> DB[(PostgreSQL)]
    G --> TG[Telegram]
    DB --> UI[React dashboard<br/>separate repo]
```

1. **Discover** — queries OpenStreetMap for `shop=beauty` / `shop=hairdresser` in 5 cities, keeps only salons with a real website (Instagram, Booksy, etc. are not websites), deduplicates by OSM id and domain (one chain = one lead).
2. **Check sites** — respects `robots.txt`, reads the home page and the contacts page, detects online booking widgets (Altegio, YCLIENTS, Booksy, EasyWeek, Fresha, BeautyPro, DIKIDI, own booking forms), chat widgets, messengers, email and phone.
   - online booking already exists → `Не підходить` (not a fit) without spending AI requests;
   - site is dead → `Немає контакту` (no contact).
3. **Qualify** — one Gemini request per salon returns a score 0–100, a reason and a short first message in Ukrainian (structured output, JSON schema). Score ≥ 60 → `Кваліфіковано` (qualified lead).
4. **Digest** — every morning a Telegram summary of the funnel plus a card per new lead with contacts and a copy-ready message draft.
5. **Errors** — if any step fails, n8n sends an alert straight to Telegram (it does not depend on the API being alive).

## Results of the first real run

| Step | Salons |
|---|---|
| Found in OpenStreetMap with a website | 336 |
| Saved as leads (without social links and chain duplicates) | 253 |
| Website actually works | 144 |
| No online booking | 70 |
| Qualified by AI (first 30 scored) | 22 |

Almost half of the websites listed in OpenStreetMap are dead (their domains have no DNS record), and almost a third of the live ones already use online booking — without the website check most "leads" would be useless.

## Decision log

The interesting part of the task was choosing a source of leads that actually works. The full path:

| # | Finding | Decision |
|---|---|---|
| 1 | First idea: online shops hiring an "order processing operator" on work.ua / robota.ua | Verify the sources before writing code |
| 2 | robots.txt allows vacancy pages; the terms of use don't forbid it explicitly | Continue |
| 3 | Both sites are behind Cloudflare — requests are blocked even from a home IP | Do not bypass bot protection → change the niche to a source with an official API |
| 4 | Google Places API: max 5 reviews, only `place_id` may be stored, needs a credit card | The salon's website is the main signal, not reviews |
| 5 | Manual check of 11 Kyiv salon sites: 8 have no online booking, email on 4 (3 of them gmail), phone on all, no Cloudflare | The signal is real; gmail published on the site is accepted |
| 6 | The task is about **finding** leads, not mass mailing | Sending is out of scope; drafts are prepared, a human sends them |
| 7 | Cost: Google Places needs a card, OpenAI API is paid, Airtable Free has 1000 API calls/month | Free stack: OpenStreetMap + Gemini free tier + PostgreSQL |
| 8 | OpenStreetMap, Kyiv: 1369 salons, 200 with a website | Enough data; ODbL allows storing it |
| 9 | Odesa and Dnipro city boundaries are tagged `place=city`, not administrative | Search cities by `place=city` |
| 10 | Some salons list Instagram or a Booksy page as their website — by domain all of them would merge into one lead | Social networks and booking platforms are not websites |
| 11 | Overpass servers are overloaded: 502, HTML instead of JSON, or an empty list without an error | Retries 5/15/45 s, fallback server, an empty answer is treated as a failure |
| 12 | Website check is free, AI is limited by the Gemini free tier | Separate `/check-sites` step; salons with booking are rejected before AI |
| 13 | Gemini free tier is counted in requests | Score + message in one request; the signature is added by code, not AI |
| 14 | `gemini-flash-latest` answers in 50–90 s, `gemini-flash-lite-latest` in ~2 s with the same quality | Use the lite model |
| 15 | If the API is down, an error alert sent through the API is lost too | n8n error workflow calls Telegram directly |

## Architecture

**Rule:** n8n only triggers on schedule. All business logic lives in FastAPI.

| Part | Technology |
|---|---|
| Orchestration | n8n (Docker) — schedule and error alerts |
| Logic | Python 3.13, FastAPI |
| Lead source | OpenStreetMap, Overpass API |
| AI | Gemini API through the OpenAI SDK (OpenAI-compatible endpoint, structured outputs) |
| Database | PostgreSQL 16, SQLAlchemy 2, Alembic |
| Notifications | Telegram Bot API |
| Dashboard | React (Vite), separate repository `leadPilot-dashboard` |
| Run | Docker Compose |

### API

All endpoints except `/health` require the `X-API-Key` header.

| Endpoint | What it does |
|---|---|
| `POST /discover` | Find salons in OpenStreetMap, save new ones as `Знайдено` |
| `POST /check-sites` | Check up to `CHECK_BATCH_SIZE` websites |
| `POST /qualify` | AI-score up to `QUALIFY_DAILY_LIMIT` salons |
| `POST /digest` | Send the Telegram summary and new lead cards |
| `GET /leads` | Leads with filters: `status`, `city`, `min_score`, `limit`, `offset` |
| `GET /leads/{id}` | One lead |
| `PATCH /leads/{id}` | Manual status: `Зв'язалися`, `Цікаво`, `Відмова` or back to `Кваліфіковано` |
| `GET /stats` | Funnel, counts by status and by city |
| `GET /health` | Health check |

Interactive docs: http://localhost:8000/docs

### Lead statuses

| Status | Meaning | Set by |
|---|---|---|
| `Знайдено` | Found in OpenStreetMap, not checked yet | system |
| `Перевірено` | Website works, no online booking — waiting for AI | system |
| `Немає контакту` | Website is dead or `robots.txt` forbids the check | system |
| `Не підходить` | Already has online booking, or AI score below the threshold | system |
| `Кваліфіковано` | Score ≥ threshold, message draft is ready — **a lead** | system |
| `Помилка` | Unexpected error, details in `error` | system |
| `Зв'язалися` / `Цікаво` / `Відмова` | Contacted / interested / declined | manually |

## Quick start

You need Docker and two free keys — no credit card anywhere.

1. **Gemini API key** — https://aistudio.google.com → *Get API key* → *Create API key*. Do not enable billing for this project.
2. **Telegram bot** — message [@BotFather](https://t.me/BotFather) `/newbot` and copy the token. Then send any message to your bot and open `https://api.telegram.org/bot<TOKEN>/getUpdates` — `"chat":{"id":...}` is your chat id.
3. **Configure:**
   ```bash
   cp .env.example .env
   ```
   Fill in `LLM_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `API_TOKEN` (any random string, e.g. `openssl rand -hex 32`) and optionally `SENDER_NAME` / `SENDER_COMPANY` for the message signature.
4. **Run:**
   ```bash
   docker compose up -d --build
   ```
   The API applies database migrations on start.
5. **Import n8n workflows:**
   ```bash
   for f in 03_errors 01_discover 02_digest; do
     docker compose exec n8n n8n import:workflow --input=/workflows/$f.json
   done
   docker compose restart n8n
   ```
6. Open http://localhost:5678, create a local n8n account, open **LeadPilot · Пошук і оцінка** and **LeadPilot · Зведення** and click **Publish**. From now on everything runs daily at 08:00 and 09:00 (Kyiv time). Each workflow also has a manual trigger for an immediate run.

Run the steps by hand instead:

```bash
TOKEN=$(grep '^API_TOKEN=' .env | cut -d= -f2)
curl -X POST localhost:8000/discover    -H "X-API-Key: $TOKEN"
curl -X POST localhost:8000/check-sites -H "X-API-Key: $TOKEN"
curl -X POST localhost:8000/qualify     -H "X-API-Key: $TOKEN"
curl -X POST localhost:8000/digest      -H "X-API-Key: $TOKEN"
```

## Development

```bash
docker compose up -d db
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
pytest
```

68 tests cover OpenStreetMap parsing and retries, deduplication, website checks (on mocked HTTP), AI answers (on a mocked client), Telegram formatting and the API. API tests run inside a transaction that is rolled back.

## Project structure

```
app/
  main.py         FastAPI endpoints
  config.py       settings from .env
  models.py       Pydantic schemas (also the JSON schema for AI)
  db.py           SQLAlchemy model and queries
  osm.py          OpenStreetMap / Overpass client
  site_check.py   salon website check
  ai.py           Gemini scoring and message draft
  telegram.py     Telegram digest
prompts/          AI prompts (Ukrainian)
n8n/              n8n workflows
alembic/          database migrations
tests/
```

## Limitations and next steps

- **OpenStreetMap is volunteer data** — part of it is outdated, and occasionally a cosmetics shop is tagged as a salon. Passing the site title to the AI would catch most of these.
- **AI sees only the findings** of the website check, not the full page text — scores are fair but not very fine-grained.
- **Messages are not sent automatically on purpose:** messengers forbid unsolicited automated messages. The system prepares the lead and the draft; a human sends it in about 15 seconds.
- **Gemini free tier** sometimes slows down; the API retries and stops politely when the quota is exhausted, leaving the rest for the next run.

## Data and ethics

- Data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, ODbL.
- Salon websites are checked gently: `robots.txt` is respected, 1–2 pages per site, pauses between requests.
- Bot protection (Cloudflare etc.) is never bypassed.
- Nothing is posted or sent to salons automatically.
