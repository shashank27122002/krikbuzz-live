# Deployment checklist

1. Provision a managed PostgreSQL database and set `DATABASE_URL`.
2. Generate a high-entropy `SECRET_KEY`; never use the example value.
3. Deploy the FastAPI service with WebSocket upgrade support. Set allowed CORS origins to the frontend domain.
4. Build and deploy `frontend` with `VITE_API_URL` pointing to the HTTPS API origin.
5. Verify `/api/health`, signup/login, `/ws`, simulator persistence, reconnect replay and chat rate limits.
6. Add Alembic migrations, Redis Streams/outbox fan-out, distributed rate limiting, LLM moderation and 50-client latency tests before production use.

Do not claim 100,000-user readiness based on the single-process in-memory WebSocket hub.
