# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

FastAPI backend of the web app in the engineering thesis project (grants and public funding for Polish SMEs, org `inzynierka-cdv`). It handles users, the company profile, project preferences, the shortlist, and **matching** a company to funding calls. It does not own call data: calls come from `loader-api` over HTTP (`GET /offers`), which serves the gold marts of the data pipeline. The browser talks to it through `frontend-app`.

## Commands

```bash
cp .env.example .env
docker compose up --build              # api on :8080 (--reload), Postgres 17 on :5432, pgAdmin on :8081
pip install -r requirements-dev.txt    # tests run on the host, not in the image
python -m pytest tests                 # all tests
python -m pytest tests/test_matching_rules.py -k region
python -m scripts.eval_matching score tests/eval/offers_snapshot.json tests/eval/match_labels.csv   # matcher vs labels
```

- Docs: http://localhost:8080/docs, schema: `/openapi.json` (the frontend generates types from it with `npm run api:gen`).
- `/calls` needs a running loader-api: by default `LOADER_API_URL=http://host.docker.internal:8000` (loader-api's own compose on the host). Without it `/calls` answers 503.

## Layout

One package per domain under `app/`, each with `router.py` and, where needed, `service.py` / `repository.py` / `models.py` / `schemas.py` / `dependencies.py`:

- `users/` – register, login (password or Google ID token), logout, `/users/me`; own JWT in an HttpOnly cookie or `Authorization: Bearer` (the header wins). Details in `README google-outh.md`.
- `companies/` – lookup by NIP/REGON/KRS in public registers (`clients/`: MF VAT whitelist, KRS, CEIDG with `CEIDG_API_TOKEN`), merged into one profile (`mappers.py`), cached 24 h in Postgres (`registry_cache.py`) and in memory (`cache.py`); `/companies/me` stores the user's company. `activity.py` holds the activity profile taxonomy.
- `preferences/` – the declared project (themes, region, amounts, support forms, state aid questions).
- `shortlist/` – calls the user saved. Reading it asks loader-api (`GET /offers/aliases`) which saved ids were merged into another offer (one call listed by two sources) and moves them to the new id; a call saved under both keeps one row. When loader-api is down or not configured the shortlist reads as stored.
- `calls/` – `/calls` (list with matching, paged), `/calls/matches`, `/calls/{id}`, `/calls/{id}/match`. `repository.py` defines `CallRepository` / `CallQuery` / `CallFacts`; `loader_repository.py` is the only implementation (HTTP to loader-api). A search engine could replace it behind the same interface.
- `matching/` – deterministic rule engine (`rules.py`, `engine.py`, `facts.py`): eligibility (`ELIGIBLE` / `MAYBE` / `NOT_ELIGIBLE`) comes only from rule outcomes; a 0–100 score ranks calls with the same eligibility. `SIZE` and `REGION` are key rules (UNKNOWN there blocks `ELIGIBLE`). The same inputs and `today` must always give the same output, so EUR→PLN is a fixed config value (`EUR_PLN_RATE`), not fetched.
- `scripts/eval_matching.py` – offline evaluation of the matcher: a frozen `/offers` snapshot (with its `today`), six companies in `tests/eval/personas.json`, and calls labelled by hand per company (`eligible`: may it apply, `fits`: does the call pay for its project). It reports the confusion matrix of verdict against label, false exclusions (target 0), precision@10 and how often a key rule is UNKNOWN. Candidates to label hide the matcher's verdict; a rerun adds only new pairs and keeps the labels.

## Things that are easy to get wrong

- **No migrations.** `app/db/session.py` creates tables on first use (`Table.create(checkfirst=True)`) and adds new columns with hand-written `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`. A new column on an existing table needs such a line, or production (which keeps its database) will break.
- **Without `DATABASE_URL`** the app falls back to in-memory repositories (data lost on restart). The logout token denylist is always in memory.
- **Without `JWT_SECRET`** a random key is generated at start (dev only): every restart logs everyone out.
- **Activity profile taxonomy** (`companies/activity.py`) is duplicated in `loader-api` (`silver.activity_profile`) and in `frontend-app` (`activityProfileLabels`). Change all three together.
- **`ai_fields`** from loader-api marks offer fields that come from the LLM. A new AI-derived field must be added in loader-api, here, and in the frontend.
- Settings are in `app/core/config.py` (pydantic-settings). `ALLOWED_ORIGINS` is a comma-separated list.

## Deployment

A push to `main` runs `.github/workflows/deploy.yml`. That workflow calls the shared `build-deploy.yml` from the `deploy` repo, which builds `api:<git-sha>` and deploys it to `vm-api`. In production (`deploy/api/compose.yaml`):

- nginx serves the app at `https://<host>/api/...` and strips the `/api` prefix, so routes here stay without it;
- the app runs on port 8080 with Postgres 18 next to it;
- `JWT_SECRET` comes from `/etc/app/secrets.env`;
- `COOKIE_SECURE=true`;
- `ALLOWED_ORIGINS=https://<host>`;
- `LOADER_API_URL=http://vm-loader:8080`.

`GOOGLE_CLIENT_ID` and `CEIDG_API_TOKEN` are not set in production yet (`infra/TODO.md`, P1 task 9). The container healthcheck calls `/health`.
