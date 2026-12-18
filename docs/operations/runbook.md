# AI Planner operations runbook

## Runtime map

- Cloudflare Pages serves `website/`.
- Cloudflare proxies the public API hostname to the selected HTTPS container host.
- The selected host runs the FastAPI container and provides secret environment variables.
- Neon/Prisma Postgres is the production database.
- Firebase Authentication supplies verified identity tokens; the backend maps them to stable internal numeric users.
- Gemini is the first AI provider, OpenRouter is the current fallback, Groq is optional, and deterministic rules are the final guarded fallback.

## Safe deploy order

1. Run the local backend, Android, and website gates in `docs/release-checklist.md`.
2. Take a database backup before any migration or import.
3. Deploy the immutable container without automatically running migrations.
4. Run Alembic migrations once from a trusted migration environment.
5. Import the verified SQLite export only after the target backup exists.
6. Verify counts, relationships, checksums, Firebase mappings, and health metadata.
7. Configure the Cloudflare API hostname after the Cloud Run endpoint is healthy.
8. Run authenticated smoke tests with synthetic accounts and no real user payloads.
9. Publish the signed APK and checksum to GitHub Releases.
10. Update the website manifest and run its validator.

## Rollback

- Re-point traffic to the previous immutable revision for application regressions.
- Disable student modes by setting `STUDENT_MODE=teacher_only`; no APK rebuild is required.
- Keep legacy JWT enabled during the migration window.
- Do not roll back a database migration by deleting columns or rows. Restore into a separate database first, verify it, and cut over deliberately.
- Revoke a provider key if exposed and create one replacement key in the same legitimate provider project.

## Provider incidents

Authentication/configuration errors are not quota failover conditions. Fix the secret or provider configuration. Eligible rate-limit, quota, timeout, network, and transient errors may move from Gemini to OpenRouter, then to Groq when configured. No provider retry may repeat an already executed planner action.

## Monitoring

Track HTTP error rate, chat latency, provider outcome, fallback count, database connection errors, migration revision, service revision, and authentication-link failures. Never log passwords, tokens, provider keys, Firebase service-account JSON, or raw private chat traces.
