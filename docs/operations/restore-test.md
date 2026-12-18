# Database restore test

Run this procedure before the first public release and after any production backup-system change.

1. Create a separate empty Neon/Prisma Postgres target. Never restore over the live database.
2. Restore the latest backup into the separate target using the provider-supported restore workflow.
3. Apply the same Alembic revision expected by the deployed Cloud Run revision.
4. Run `backend\venv\Scripts\python.exe backend\scripts\verify_migration.py` with the restored database URL and the source manifest.
5. Compare row counts, foreign-key checks, explicit numeric IDs, and manifest checksums.
6. Exercise a synthetic login, read-only planner listing, chat proposal, confirmation guard, and undo path.
7. Record restore duration, revision, row counts, and pass/fail in private operator notes.
8. Delete the separate test target after verification.

A backup is not considered tested until a separate restore passes. Never copy a production connection string, password, token, or user payload into this document or a repository log.
