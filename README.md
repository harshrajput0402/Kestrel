# Kestrel: AI financial research desk

Two CrewAI agents research a company on the live web and write a sourced report.
You type a company name in the browser and watch both agents work.

| Agent | Role | Tool |
|---|---|---|
| Senior Financial Researcher | Finds current facts, news, performance, risks, outlook | Serper web search |
| Market Analyst and Report Writer | Turns the research into an executive-summary report | none (reasoning only) |

Model: `gemini/gemini-3.5-flash-lite`. Search: Serper.dev.

## Run with Docker (recommended)

```bash
cp .env.example .env        # then paste GEMINI_API_KEY and SERPER_API_KEY
docker compose up --build
```
Open http://localhost:8000. Saved reports live in the `kestrel-data` volume.

Preview the UI with no keys: `KESTREL_DEMO=1 docker compose up --build`.

## Deploy on Render

1. Push this folder to a GitHub repo (`.env` is git-ignored; never commit keys).
2. Render dashboard: **New > Blueprint**, pick the repo. Render reads `render.yaml`.
3. When prompted, enter `GEMINI_API_KEY`, `SERPER_API_KEY` and `KESTREL_PASSWORD`.
   `KESTREL_USER` defaults to `admin`; `KESTREL_SECRET` is generated for you.
4. Deploy. Open the `.onrender.com` URL and sign in.

Notes: the `starter` plan is used because persistent disks (saved reports) need a paid plan.
Keep one instance only; live progress is held in memory. The server refuses to start on Render
without `KESTREL_PASSWORD`.

## Run without Docker

```bash
pip install uv
uv sync
cp .env.example .env        # add your keys
uv run kestrel              # serves http://localhost:8000
```
The original terminal flow still works: `uv run financial_researcher`.

## Project map

```
src/financial_researcher/
  config/agents.yaml   who the agents are (role, goal, backstory, model)
  config/tasks.yaml    what each agent must do and produce
  crew.py              wires agents + tasks + SerperDevTool into a Crew
  main.py              original CLI entry point
  server.py            FastAPI API: login, start run, live events (SSE), history
  web/                 the Kestrel frontend (HTML, CSS, JS, local fonts)
Dockerfile, docker-entrypoint.sh, docker-compose.yml, render.yaml, .env.example
```

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/runs` | start a run: `{"company": "Nvidia"}` |
| GET | `/api/runs` | list saved runs |
| GET | `/api/runs/{id}` | full run: events and report |
| GET | `/api/runs/{id}/stream` | live Server-Sent Events |
| GET | `/api/runs/{id}/report.md` | download report |
| DELETE | `/api/runs/{id}` | delete a finished run |
| GET | `/api/health` | key and mode check |

Reports are informational and must not be used for trading decisions.
