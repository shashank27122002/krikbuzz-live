# Krikbuzz Live 🏏

A mobile-first real-time cricket match centre built for the Hurix AI Build challenge. React + TypeScript frontend, FastAPI backend, SQL persistence, WebSockets, a continuous demo ball simulator, fan predictions, leaderboard, chat and match-data Q&A.

> **Implementation status:** Working foundation / challenge implementation in progress. The current demo includes the REST contract, a 3-second simulator, ordered ball persistence and WebSocket delivery/replay. AI commentary and Q&A use deterministic, data-grounded fallback logic; provider-backed LLM commentary and semantic moderation are follow-up tasks. Redis horizontal fan-out and 50-client load tests are also still required before claiming scale readiness.

## Stack
- React 18, TypeScript, Vite, Lucide
- Python 3.12, FastAPI, SQLAlchemy
- SQLite for quick local start; PostgreSQL through Docker Compose
- FastAPI WebSocket hub
- JWT bearer authentication and bcrypt password hashing

## Run locally

### API
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
SQLite creates `backend/krikbuzz.db` automatically. The `demo` match is seeded and the simulator starts with the API, generating a delivery every three seconds.

### Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. API docs: http://localhost:8000/docs.

### PostgreSQL with Docker
```bash
# from repository root
docker compose up --build
```
Compose starts PostgreSQL, API and Vite frontend. Web: http://localhost:5173.

## Required API paths

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| POST | `/api/auth/signup` | Create fan account and JWT |
| POST | `/api/auth/login` | Login and JWT |
| GET | `/api/matches` | Match list |
| GET | `/api/matches/{id}/balls?since=0` | Ordered replay after sequence |
| WS | `/ws?matchId=demo&since=0` | Replay then live messages |
| POST | `/api/matches/{id}/predictions` | One prediction per fan / innings / over |
| GET | `/api/matches/{id}/leaderboard` | Scored prediction leaderboard |
| POST | `/api/matches/{id}/chat` | Fan chat, 5 messages / 10 seconds |
| POST | `/api/matches/{id}/ask` | Grounded match-data Q&A |
| POST | `/api/matches/{id}/simulate` | Admin-only immediate simulated ball |

Additional score snapshot: `GET /api/matches/{id}/score`.

## WebSocket reconnect design
1. Client stores the greatest `seq` it has applied.
2. It connects with `matchId` and `since` query parameters.
3. Server accepts the socket and captures a database high-water sequence.
4. Persisted balls in `(since, high-water]` are sent in ascending sequence order.
5. Server drains any balls committed during replay before entering its live receive loop.
6. Client ignores duplicates (`seq <= lastSeq`).

The included hub is in-memory and intended as a single-process baseline. Concurrent simulator/replay handoff needs automated stress tests; use a transactional outbox or Redis Stream for a strict multi-instance lossless design.

## Roles
Public signup always assigns `fan`; clients cannot choose `admin`. Promote a trusted local account directly in the database:
```sql
UPDATE users SET role = 'admin' WHERE email = 'your-admin@example.com';
```
Log in again to obtain a token carrying the updated role. Never expose an admin signup route or commit production secrets.

## Predictions and scoring
Predictions are accepted only for the next over and the database unique constraint prevents duplicate entries per user/match/innings/over. After six legal balls, predictions score 10 points for the exact bucket, 3 for an adjacent bucket, and 0 otherwise. Wides/no-balls add runs but do not advance the legal-ball count.

## AI grounding and limitations
- Ball commentary runs asynchronously and does not delay ball publication. It currently uses a deterministic offline-safe template derived only from the saved delivery.
- Ask the Match answers supported questions from SQL aggregates and explicitly declines questions not supported by stored data. It does not currently call an LLM.
- Chat moderation currently uses a small deterministic blocklist plus rate limiting; it is not semantic AI moderation yet.
- Before submission, configure Gemini/Groq moderation and commentary adapters with strict timeouts and test the actual provider integration. Never let an LLM calculate authoritative score totals or invent missing stats.

## Tests
```bash
cd backend
pip install -r requirements.txt
pytest -q
```

## Production / deployment checklist
- Use managed PostgreSQL and a strong random `SECRET_KEY`.
- Set `VITE_API_URL` to the public API origin and CORS to the exact frontend origin.
- Serve WebSockets over `wss://` behind a proxy configured for connection upgrades.
- Add Alembic migrations, Redis-backed cross-instance fan-out, durable ordered event replay, distributed chat rate limits, provider-backed moderation and load tests.
- Run a 50-client test that verifies every expected sequence reaches every client within one second, with reconnect clients receiving all missed events in order.
