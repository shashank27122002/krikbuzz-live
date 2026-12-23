# Scaling and walkthrough notes

## 50 connected clients

Test with a load generator that opens 50 WebSocket clients, records arrival timestamps for every sequence and asserts: all clients see every expected sequence, no duplicates, ascending order, and a maximum fan-out delay below 1 second. Run with clients reconnecting at random sequence offsets. Keep the ball simulator writing every 3 seconds during the test.

## Two API instances

The in-memory `MatchHub` is process-local. Replace it with Redis Pub/Sub for cross-instance fan-out, while PostgreSQL remains the source of truth. Publish only after the ball transaction commits. Every instance subscribes to the match channel and broadcasts to its local sockets. For replay/live handoff at scale, use a single ordered Redis Stream (or Postgres sequence + transactional outbox) and consumer offsets; Pub/Sub alone is not durable and can lose messages while a node is disconnected.

## What fails first at 100,000 fans?

Likely first limits: per-process socket count and memory, broadcast fan-out CPU/event-loop time, database connection pool exhaustion if each socket queries the database, and synchronized reconnect bursts. Avoid one DB connection per socket; use bounded pools, cache match snapshots, shard match rooms, use Redis Streams/pub-sub, add backpressure and horizontal WebSocket gateways. Keep the ball write path isolated from LLM work. Monitor publish-to-client p50/p95/p99, queue depth, dropped socket counts, replay lag and DB pool saturation.

## AI guardrails

- Commentary input: only the just-recorded ball fields; no free-form model inference about unseen context.
- AI result: displayed as editorial text, never used to change score state.
- Ask endpoint: query structured statistics first; provide only retrieved values to the LLM for natural-language phrasing. If no matching query exists, return an explicit unsupported-data answer.
- Moderation: semantic classifier + deterministic policy checks, with explicit refusal path returning HTTP 422; do not send secrets or tokens to the model.
