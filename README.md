## Agentic Job Applier – Documentation

This project is an **agentic job applier**: a FastAPI backend that ingests your resume, continuously discovers remote-friendly roles, scores job matches using an LLM + keyword heuristics, and coordinates semi-automated applications. Telegram is the primary user interface.

This README gives a practical overview:

- **High-level design (HLD)**
- **Low-level design (LLD)**
- **How to run locally**
- **How to run tests (API + module-level)**
- **How to build and deploy**

For a more detailed architecture plan, see the internal design document in `.cursor/plans/`.

---

## High-level design (HLD)

- **Backend service**
  - Python 3.11+, FastAPI app in `app/main.py`.
  - Async SQLAlchemy with an async engine (`app/db.py`) against:
    - SQLite (default, for local/dev and tests).
    - PostgreSQL via `asyncpg` when `database_url` is a Postgres URL.
  - Core models in `app/models.py`:
    - `User`, `Profile`, `Job`, `JobMatch`, `Application`.
- **Services**
  - `app/services/profile_service.py` – resume ingestion and profile creation/update via `LLMClient`.
  - `app/llm/client.py` – pluggable LLM abstraction (OpenAI or heuristic fallback).
  - `app/services/keyword_matcher.py` – cheap keyword-based scoring between profile and job.
  - `app/services/matching_service.py` – combines keyword + LLM score, manages `JobMatch` records and match cache.
  - `app/services/application_service.py` – orchestrates application workflow for in-memory demo sources.
  - `app/services/job_sources/*` – in-memory job sources and extensible interface for real job boards.
  - `app/scheduler/tasks.py` – periodic job discovery and match computation.
  - `app/services/telegram_bot.py` – Telegram-facing orchestration (webhook handlers live in routes).
- **API layer**
  - `app/api/routes/profile.py`
    - `POST /api/profiles/resume` – ingest resume (form-data text or file) and upsert a profile.
  - `app/api/routes/applications.py`
    - Endpoints for inspecting/triggering application workflows (MVP-level).
  - `app/api/routes/telegram.py`
    - Webhook endpoints for Telegram updates and simple bot flows.
  - System endpoints in `app/main.py`:
    - `GET /` – basic app info.
    - `GET /health` – DB connectivity check.
    - `GET /metrics` – lightweight JSON metrics (jobs, matches, applications, scheduler stats).
- **Scheduler / agentic loop**
  - Background scheduler (`scheduler_loop` in `app/scheduler/tasks.py`) periodically:
    - Queries job sources for new listings.
    - Inserts `Job` rows and updates `JobMatch` / cache.
  - Designed to later integrate with Telegram notifications and approval-based application workflows.

---

## Low-level design (LLD)

### Configuration (`app/config.py`)

- `Settings` (Pydantic `BaseSettings`) reads from environment and `.env`:
  - `app_name`, `environment`.
  - `database_url` (default: `sqlite+aiosqlite:///./jobs.db`).
  - LLM fields: `llm_provider`, `llm_api_key`, `llm_model`.
  - Telegram: `telegram_bot_token`, `telegram_webhook_secret`.
  - Matching/application tuning:
    - `default_match_threshold`, `max_applications_per_day`.
  - Scheduler:
    - `scheduler_enabled`, `scheduler_search_interval_seconds`.

### Database and models

- **DB setup (`app/db.py`)**
  - `Base` – SQLAlchemy declarative base.
  - `engine` – async engine created from `settings.database_url`.
  - `AsyncSessionLocal` – async session factory.
  - `get_session()` – async dependency for FastAPI routes.
- **Core entities (`app/models.py`)**
  - `User`
    - `telegram_user_id` (unique), `telegram_username`, `timezone`, `created_at`.
    - Relationships: `profile` (1–1), `matches`, `applications`.
  - `Profile`
    - `raw_resume_text`, `parsed_data` (JSON from LLM), `embedding` (list[float] or None).
    - Preference fields (`preferred_locations`, `preferred_titles`, `blacklisted_companies`, `salary_expectation`).
  - `Job`
    - Metadata: `source`, `external_id`, `title`, `company`, `location`, `is_remote`, `salary`, `url`.
    - Content: `raw_description`, `normalized_description`.
  - `JobMatchStatus` (string constants) and `JobMatch`
    - Fields: `user_id`, `job_id`, `match_score`, `explanation`, `missing_points`, `status`.
  - `ApplicationStatus` and `Application`
    - Fields: `user_id`, `job_id`, `method` (`api` / `browser` / `manual`), `external_application_id`, `status`, `error_message`.

### Matching flow (LLD)

- **Keyword matcher (`app/services/keyword_matcher.py`)**
  - `_simple_tokenize(text)`:
    - Lowercases, splits on non-alphanumeric characters, normalizes Postgres variants to `"postgres"`.
  - `_tokens_from_profile(summary, resume_text)`:
    - Aggregates tokens from `skills`, `tech_stack`, `domains`, `preferred_titles`, `preferred_locations`, etc.
  - `_tokens_from_job(job)`:
    - Tokens from title, company, location, and description.
  - `keyword_match_profile_job(profile, job)`:
    - Computes:
      - `keyword_score` in \[0, 100].
      - `profile_keywords`, `job_keywords`.
      - `overlap_keywords`, `missing_keywords` (job tokens not in profile).
- **LLM client (`app/llm/client.py`)**
  - `LLMClient`:
    - `extract_profile(resume_text)`:
      - If `llm_provider == "openai"` and key present → calls OpenAI Chat Completions with JSON response.
      - Else → `_fallback_extract_profile` heuristic that:
        - Detects known keywords in resume (`python`, `fastapi`, `kubernetes`, etc.).
        - Returns structured `parsed_data`.
    - `embed_text(text)`:
      - Deterministic pseudo-embedding (8-dim normalized vector) suitable for simple similarity or storage.
    - `score_job_match(...)`:
      - If configured, uses OpenAI to return JSON with `match_score`, `explanation`, `missing_points`.
      - Otherwise uses `_fallback_score_job_match` heuristic overlap between profile tokens and JD tokens.
    - `_normalize_match_response(data)`:
      - Clamps score to \[0, 100].
      - Coerces explanation to string.
      - Normalizes `missing_points` into `List[str>`, treating bare strings as a single element.
  - Module-level `llm_client = LLMClient()`.
- **Match computation (`app/services/matching_service.py`)**
  - `score_job_for_user(session, user_id, job_id)`:
    - Loads `User` and `Profile` (\+ `Job`) via `AsyncSession.get`.
    - Calls internal `_compute_match(user, profile, job)`.
    - Upserts a `JobMatch` record, setting status to `pending`, then commits and refreshes.
  - `_compute_match(user, profile, job)`:
    - Always computes `keyword_result = keyword_match_profile_job(profile, job)`.
    - Consults `match_cache.get_match_cache_entry(user.id, job.id)`.
    - If cache lacks LLM fields:
      - Calls `llm_client.score_job_match(...)`.
      - Updates cache via `match_cache.upsert_match_cache_entry`.
    - Normalizes `match_score`, `explanation`, `missing_points` (with robust type handling).
    - Returns a dict used to populate `JobMatch`.

### Profile ingestion (LLD)

- `ingest_resume_and_create_or_update_profile(session, telegram_user_id, telegram_username, timezone, resume_text)`
  - Validates `resume_text` non-empty.
  - Looks up `User` by `telegram_user_id`; creates or updates username/timezone.
  - Calls `llm_client.extract_profile` and `llm_client.embed_text`.
  - Fetches existing `Profile` via explicit `select(Profile).where(Profile.user_id == user.id)` (avoids async lazy-loading issues).
  - Creates or updates `Profile` fields and preferences; commits and refreshes.

### Application workflow (LLD)

- `run_application_workflow(session, application_id)` in `app/services/application_service.py`:
  - Loads `Application` via `AsyncSession.get`; refreshes `job` and `user` relationships.
  - If `job.source` in the in-memory demo set and method is:
    - `"api"` → `_apply_in_memory_via_api`.
    - `"browser"` → `_apply_in_memory_via_browser`.
    - Otherwise → `NotImplementedError` with a clear error message.
  - Catches exceptions:
    - On error, marks `Application` as `FAILED` with `error_message`.
    - On success, marks `SUCCEEDED` and sets `external_application_id`.
  - Commits and returns the updated `Application`.

---

## Running the project locally

### Prerequisites

- Python **3.11+**
- `virtualenv` or `venv`
- (Optional) PostgreSQL database if you want to use Postgres instead of SQLite.

### 1. Create and activate a virtual environment

```bash
cd applier
python -m venv .venv
source .venv/bin/activate  # macOS/Linux
# .venv\Scripts\activate   # Windows PowerShell
```

### 2. Install dependencies

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure environment

Create a `.env` in the project root if needed:

```bash
cp .env.example .env  # if you add one
```

Typical variables:

```env
ENVIRONMENT=dev
DATABASE_URL=sqlite+aiosqlite:///./jobs.db

TELEGRAM_BOT_TOKEN=your_telegram_bot_token
TELEGRAM_WEBHOOK_SECRET=some-secret

LLM_PROVIDER=openai
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4.1-mini
```

If `DATABASE_URL` is omitted, the default SQLite path from `Settings` is used.

### 4. Run the FastAPI app

```bash
uvicorn app.main:app --reload
```

The app will be available at `http://127.0.0.1:8000`.

- `GET /` – sanity check.
- `GET /health` – DB connectivity.
- `GET /metrics` – metrics snapshot.

You can explore the interactive docs at:

- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/redoc`

---

## Testing

The project uses **pytest** + **pytest-asyncio** and leans heavily on async tests.

### 1. Full test suite

From the project root:

```bash
pytest
```

What gets exercised:

- **API & integration tests**
  - `tests/test_main_and_routes.py` – root and health endpoints.
  - `tests/test_integration_application.py` – end-to-end flow with a real async DB and `/metrics`.
- **Module-level tests**
  - `tests/test_profile_service.py` – resume ingestion and profile updates.
  - `tests/test_matching_service.py` – job matching, cache behavior, and LLM normalization.
  - `tests/test_application_service.py` – application workflow for API/browser and error paths.
  - `tests/test_keyword_matcher.py` – tokenizer and keyword overlap behavior.
  - `tests/test_match_cache.py` – caching utilities.
  - `tests/test_scheduler_tasks.py` – scheduler search cycle with in-memory job sources.
  - `tests/test_llm_client.py` – LLM client normalization and fallbacks.
  - `tests/test_telegram_bot.py`, `tests/test_job_sources_in_memory.py` – Telegram and in-memory job source behavior.

### 2. API testing (manual)

With the app running via Uvicorn:

- **Profile ingestion**

```bash
curl -X POST "http://127.0.0.1:8000/api/profiles/resume" \
  -F "telegram_user_id=123" \
  -F "telegram_username=john_doe" \
  -F "timezone=Asia/Kolkata" \
  -F "resume_text=Senior Python engineer with FastAPI experience."
```

Expected response: JSON describing the created/updated profile, including parsed data and preferences.

- **Health & metrics**

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/metrics
```

Use these to verify DB connectivity and basic observability.

---

## Deployment

### 1. Docker build

The repo ships with a `Dockerfile` configured for production-style images:

```bash
docker build -t agentic-job-applier .
```

Run locally:

```bash
docker run --rm -p 8000:8000 \
  -e DATABASE_URL="sqlite+aiosqlite:///./jobs.db" \
  -e TELEGRAM_BOT_TOKEN=your_telegram_bot_token \
  -e TELEGRAM_WEBHOOK_SECRET=some-secret \
  -e LLM_PROVIDER=openai \
  -e LLM_API_KEY=sk-... \
  agentic-job-applier
```

### 2. CI/CD (GitHub Actions)

- `.github/workflows/ci.yml`
  - Typical steps:
    - Set up Python.
    - Install dependencies.
    - Run tests with `pytest`.
- `.github/workflows/deploy.yml`
  - Intended to:
    - Build and push the Docker image.
    - Deploy to the chosen target (e.g., Azure, AWS, or other container platform).

Update these workflows with your registry and environment details (image name, registry URL, deployment steps).

### 3. Production configuration hints

- Use **PostgreSQL** for production:
  - `DATABASE_URL=postgresql+asyncpg://user:password@host:5432/dbname`
- Set appropriate secrets for:
  - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`.
  - `LLM_API_KEY`, and potentially `LLM_MODEL`.
- Consider:
  - Externalizing scheduler interval and thresholds via env vars.
  - Adding proper logging configuration (e.g., structlog or standard logging).

---

## Extensibility notes

- **Adding a new job source**
  - Implement the abstract interface in `app/services/job_sources/base.py`.
  - Register the source in `app/scheduler/tasks.py` so it participates in search cycles.
- **Changing LLM provider**
  - Extend `LLMClient` with a new `_extract_profile_*` / `_score_job_match_*` implementation.
  - Switch `settings.llm_provider` and related settings.
- **Enhancing Telegram flows**
  - Add commands/handlers under `app/api/routes/telegram.py` and corresponding service functions in `app/services/telegram_bot.py`.

This README should give you a complete picture of the system, how components fit together (HLD/LLD), how to run and test it locally, and how to containerize and deploy it. Adjust configuration examples and workflow files to match your actual infrastructure and secrets management.

