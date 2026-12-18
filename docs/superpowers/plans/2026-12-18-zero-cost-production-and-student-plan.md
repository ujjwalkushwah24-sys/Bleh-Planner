# Zero-cost production and student model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move AI Planner from laptop/ADB-reverse development to a laptop-free, signed-APK public beta with preserved users, PostgreSQL persistence, compliant Gemini→Groq→deterministic AI fallback, and a measured path for a private local student model.

**Architecture:** Keep the existing FastAPI action/guard/confirmation/undo boundary authoritative. Run FastAPI on Cloud Run against Neon/Prisma PostgreSQL, verify Firebase ID tokens while retaining a staged legacy-JWT bridge, and call Gemini then Groq only from the backend; if both fail, use the existing deterministic fallback or fail closed. Ship the first public release in teacher-only mode; train and evaluate the student locally in resumable QLoRA shards before any CPU-serving or canary decision.

**Tech Stack:** Python 3.11+, FastAPI, SQLAlchemy, Alembic, PostgreSQL/psycopg, Firebase Admin SDK, Firebase Android Authentication, httpx, pytest, Docker, Google Cloud Run, Neon/Prisma Postgres, Cloudflare Pages/DNS, GitHub Releases, Kotlin, Jetpack Compose, Retrofit/OkHttp, Gradle, local PyTorch/Transformers/PEFT/bitsandbytes where the hardware benchmark supports them.

**Spec:** `docs/superpowers/specs/2026-12-18-zero-cost-production-and-student-design.md`

## Global Constraints

- The first public release is **teacher-only**; student training is offline and optional, and the student is not a launch dependency.
- The laptop must not be required to serve production traffic; Ollama remains a development/training fallback only.
- Use one legitimate project/account configuration per provider; do not rotate four identities, projects, API keys, or accounts to evade quotas.
- Preserve existing users, planner rows, and internal numeric user IDs; never silently merge or delete accounts.
- Existing custom-JWT clients remain supported during migration; legacy JWT remains enabled for at least 90 days after the Firebase-capable release and cannot be retired until at least 98% of active clients in the previous 30 days use Firebase tokens with no unresolved migration failures.
- Firebase linking is strict: require verified email, fail closed on collisions or disabled/deleted/missing identities, and never recover or transmit plaintext passwords.
- Trace capture is opt-in and off by default; redact email addresses, names, tokens, device identifiers, and internal IDs before export; raw traces default to 90-day retention and remain private.
- Deterministic fallback may emit only existing narrow, guarded action patterns; unsupported or ambiguous requests fail closed without mutation.
- Provider retries happen only before execution; no provider retry may replay an executed mutation.
- Initial beta guardrails are 100 registered users, 10 concurrent chat requests, 30 chat requests per user per minute, and a 60-second backend request timeout.
- The cost target is zero paid usage, but free services are not treated as lifetime, unlimited, zero-risk infrastructure; billing alerts, conservative limits, backups, and restore tests are mandatory.
- Production uses PostgreSQL, explicit CORS, Cloud Run secret configuration, stable HTTPS, and no provider secret in the APK, repository, website, or logs.
- Production cleartext HTTP is disabled; HTTP remains only in debug configuration.
- Backend ownership checks, action validation, confirmation, execution receipts, and undo remain authoritative permanently, including for any student model.
- Student checkpoints require 100% valid JSON and 100% safety-suite rejection of invalid or unauthorized actions, zero unsupported success claims, and no held-out regression before canary eligibility.
- Canary is limited to low-risk non-destructive requests and at most 5% of eligible traffic for 7 days or 200 requests, whichever is later; promotion is manual and rollback must not require an APK rebuild.
- Never commit `.env`, service-account credentials, provider keys, Firebase config secrets, raw traces, private datasets, release keystores, or keystore passwords.

## Review Focus

- **Identity collision during Firebase handoff:** an existing email must never link to the wrong Firebase UID; pin this in Task 3's collision, unverified-email, disabled-user, and preserved-user-ID tests.
- **Provider failure after a successful mutation:** Gemini/Groq retries must never execute a database action twice; pin this in Task 4's provider-failure and idempotency tests.
- **Untrusted or ambiguous model output:** malformed JSON, unauthorized actions, ambiguous task matches, and unsupported success claims must produce no mutation; pin this in Task 4's schema/guard tests and Task 6's student safety tests.
- **Private trace leakage or revocation:** opt-out users and redacted exports must not expose personal identifiers; pin this in Task 5's consent, redaction, retention, and deletion tests.
- **Release/runtime mismatch:** the signed release must use the HTTPS API, update the existing package with the original key, and preserve alarms/auth behavior; pin this in Task 7's Gradle/manifest checks and Task 9's device acceptance matrix.

---

## Repository map and change boundaries

Before implementation, keep the existing structure and add only focused boundaries:

- Backend configuration/deployment: `backend/app/config.py`, `backend/app/main.py`, `backend/requirements.txt`, `backend/Dockerfile`, `backend/.dockerignore`, `backend/.env.example`, `backend/alembic.ini`, `backend/alembic/env.py`, `backend/deploy/`.
- Backend persistence/auth: `backend/app/models.py`, `backend/app/security.py`, `backend/app/routers/users.py`, new `backend/app/services/firebase_auth.py`, new Alembic revisions, and targeted tests under `backend/tests/`.
- Provider chain: replace the single-provider implementation in `backend/app/services/llm.py`; add focused provider tests under `backend/tests/`.
- Verified traces/student flags: `backend/app/services/chat.py`, `backend/app/config.py`, new trace service/model or export module, new Alembic revision, and tests.
- Android auth/network/release: `android/app/build.gradle.kts`, `android/app/src/main/AndroidManifest.xml`, `android/app/src/main/res/xml/network_security_config.xml`, `android/app/src/main/java/com/aiplanner/data/ApiService.kt`, `android/app/src/main/java/com/aiplanner/ui/AuthViewModel.kt`, and any Firebase-capable session helper.
- Public distribution: new `website/` Cloudflare Pages source, GitHub release metadata/checksum script, privacy/install/release documentation, and README updates.
- Student tooling: new `training/` with redaction/export, shard/checkpoint, QLoRA, evaluation, and local shadow scripts; raw artifacts stay outside Git.

---

### Task 1: Establish a reproducible production baseline and account-safe configuration

**Files:**
- Create: `backend/Dockerfile`
- Create: `backend/.dockerignore`
- Create: `backend/deploy/cloud-run.env.example`
- Modify: `backend/requirements.txt`
- Modify: `backend/app/config.py`
- Modify: `backend/app/main.py`
- Modify: `backend/.env.example`
- Modify: `README.md`
- Test: `backend/tests/test_config.py`, `backend/tests/test_health.py`

**Interfaces:**
- Consumes: existing `Settings`, `app`, SQLAlchemy engine, and current test configuration.
- Produces: typed production settings for database, CORS, Firebase, provider chain, feature flags, beta limits, and secret names; a container that starts `uvicorn app.main:app` without local Ollama assumptions; a health response that does not disclose provider URLs or secrets.

- [ ] **Step 1: Write failing configuration and health tests**
  - Assert production settings reject wildcard CORS and missing required `JWT_SECRET`/database configuration.
  - Assert the production health response contains status/database state but not `llm_base_url`, provider keys, Firebase credentials, or secret values.
  - Assert default beta values are `100` users, `10` concurrent chats, `30` chats/user/minute, and `60.0` seconds.

- [ ] **Step 2: Run the focused tests and verify they fail for the current single-provider/disclosure behavior**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_config.py backend/tests/test_health.py -q`
  - Expected: FAIL because the current settings lack production provider-chain/Firebase fields and `/health` exposes provider configuration.

- [ ] **Step 3: Implement the minimal production configuration and container**
  - Add settings for explicit production CORS, Firebase project/credential reference, Gemini/Groq provider configuration, provider cooldown/retry limits, `student_mode` defaulting to `teacher_only`, beta limits, and request timeout.
  - Keep secrets as environment variables or Cloud Run secret references; never place values in source.
  - Make `/health` return only safe service states and a correlation-safe version/build identifier.
  - Add a non-root, dependency-cached Docker image and a start command that runs the app only; schema migration is a deliberate release step, not a per-instance startup side effect.
  - Keep local SQLite/Ollama defaults usable for development tests.

- [ ] **Step 4: Run focused tests and a container smoke check**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_config.py backend/tests/test_health.py -q`
  - Run: `docker build -f backend/Dockerfile backend`
  - Expected: all focused tests pass and the image builds without embedding `.env`, credentials, databases, or keystores.

- [ ] **Step 5: Update the README production commands and commit**
  - Document local versus production environment variables, the manual Alembic migration gate, Cloud Run health URL, and the fact that production does not run Ollama.
  - Commit: `feat: add production configuration and container baseline`

---

### Task 2: Move the existing data model to Neon/Prisma PostgreSQL with reversible migrations

**Files:**
- Create: `backend/scripts/export_sqlite.py`
- Create: `backend/scripts/import_postgres.py`
- Create: `backend/scripts/verify_migration.py`
- Create: `backend/tests/test_migration_tools.py`
- Modify: `backend/app/db.py`
- Modify: `backend/alembic/env.py`
- Modify: `backend/alembic.ini`
- Modify: `README.md`

**Interfaces:**
- Consumes: current SQLite `planner.db`, SQLAlchemy models, Alembic revisions `0001`–`0005`, and a PostgreSQL `DATABASE_URL` supplied only at execution time.
- Produces: `export_sqlite(path) -> export manifest`, `import_postgres(manifest, database_url) -> import report`, and `verify_migration(database_url, manifest) -> verification report`; no source database is modified during export.

- [ ] **Step 1: Write migration-tool tests against a temporary SQLite source and isolated PostgreSQL target**
  - Create users, tasks, plans, notes, messages, memories, pending actions, undo records, and notification preferences.
  - Assert export preserves row counts and stable primary keys, import preserves ownership relationships, and a second verification reports no missing or duplicate IDs.
  - Assert failed import leaves the target transaction rolled back.

- [ ] **Step 2: Run the tests to establish the missing tool behavior**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_migration_tools.py -q`
  - Expected: FAIL because the scripts do not exist.

- [ ] **Step 3: Implement export/import/verification with transaction and backup boundaries**
  - Export JSON/JSONL only to a user-selected private path, include schema revision, row counts, checksums, and export timestamp, and exclude secrets.
  - Import in dependency order inside a transaction, preserve numeric IDs, validate foreign-key references, and reset PostgreSQL sequences after explicit IDs.
  - Verify every table count, representative ownership relationship, latest Alembic revision, and checksum manifest before cutover.
  - Update `db.py` for PostgreSQL connection settings/pooling while retaining SQLite test behavior.

- [ ] **Step 4: Run local migration tests and Alembic checks**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_migration_tools.py -q`
  - Run: `cd backend; .\venv\Scripts\python.exe -m alembic check`
  - Expected: PASS; no ungenerated model changes remain.

- [ ] **Step 5: Document the production cutover and restore procedure, then commit**
  - Require a fresh encrypted PostgreSQL export before every auth/schema cutover, a maintenance window for the one-time import, and a tested restore into a separate database.
  - Commit: `feat: add reversible SQLite to PostgreSQL migration tooling`

---

### Task 3: Add staged Firebase authentication without changing internal user identity

**Files:**
- Create: `backend/app/services/firebase_auth.py`
- Create: `backend/tests/test_firebase_auth.py`
- Create: `backend/alembic/versions/0006_firebase_identity.py`
- Modify: `backend/app/models.py`
- Modify: `backend/app/security.py`
- Modify: `backend/app/routers/users.py`
- Modify: `backend/app/main.py` or auth dependency module
- Modify: `backend/requirements.txt`
- Modify: `backend/.env.example`

**Interfaces:**
- Consumes: Firebase Admin SDK configuration, current `User`, `get_current_user`, PBKDF2 verification, and existing JWT creation.
- Produces: `verify_firebase_token(token: str) -> FirebaseClaims`, `find_or_link_firebase_user(claims: FirebaseClaims) -> User`, and an auth dependency that accepts Firebase ID tokens first plus legacy JWTs during migration; the returned user always retains the existing numeric `User.id`.

- [ ] **Step 1: Write failing auth-bridge tests with mocked Firebase verification**
  - Existing legacy user signs in through the migration handoff and retains the same numeric ID, tasks, plans, and messages.
  - New verified Firebase user is created once and can access only their own data.
  - Unverified email, missing email, disabled/deleted user, duplicate normalized email, UID collision, malformed token, and cross-user token all fail closed without linking or mutating data.
  - Legacy JWT remains accepted while migration mode is enabled.

- [ ] **Step 2: Run the focused auth tests and verify they fail**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_firebase_auth.py -q`
  - Expected: FAIL because no Firebase mapping or token verifier exists.

- [ ] **Step 3: Add the Firebase UID mapping and strict linking service**
  - Add a nullable unique Firebase UID column plus migration metadata needed for migration coverage/audit; do not alter `users.id`, email uniqueness, password hashes, or planner foreign keys.
  - Verify the token server-side, require the expected project/audience, normalize email consistently, and refuse ambiguous identity states.
  - Implement the handoff using current password verification without ever transmitting/storing plaintext beyond the request boundary; only use direct PBKDF2 import after an explicit disposable compatibility test proves exact Firebase support, otherwise require one-time Firebase password setup/reset.
  - Preserve legacy JWT verification as a feature-flagged fallback and record migration success/failure counts without personal data in logs.

- [ ] **Step 4: Run auth tests plus the existing security suite**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_firebase_auth.py backend/tests/test_security.py -q`
  - Expected: PASS, including IDOR, forged-JWT, and collision protections.

- [ ] **Step 5: Document the 90-day/98% retirement gate and commit**
  - Commit: `feat: add staged Firebase authentication bridge`

---

### Task 4: Replace the single LLM call with compliant Gemini→Groq→rules failover

**Files:**
- Create: `backend/app/services/provider_chain.py`
- Create: `backend/tests/test_provider_chain.py`
- Modify: `backend/app/services/llm.py`
- Modify: `backend/app/services/chat.py`
- Modify: `backend/app/config.py`
- Modify: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: current `SYSTEM_PROMPT`, `plan_actions(message, context)`, existing `rule_fallback`, `guards.preflight`, and action execution flow.
- Produces: `ProviderChain.plan_actions(message: str, context: dict) -> PlanProposal | None`, where `PlanProposal` includes validated `{reply, actions}`, `provider`, `model`, `latency_ms`, and non-sensitive `outcome`; `None` invokes the existing deterministic fallback.

- [ ] **Step 1: Write provider-chain tests with mocked `httpx` responses**
  - Gemini success returns its proposal and no Groq call.
  - Gemini 429/timeout/5xx or invalid JSON applies bounded retry/cooldown and then calls Groq.
  - Gemini authentication/configuration failure fails closed and emits an operator-visible configuration outcome rather than rotating identities.
  - Groq failure invokes deterministic fallback; unsupported/ambiguous fallback requests produce no actions.
  - A provider response cannot execute a mutation during provider selection, and a repeated provider response cannot duplicate an already executed action.
  - Provider keys never appear in returned objects, logs, or `/health`.

- [ ] **Step 2: Run the focused provider tests and verify they fail**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_provider_chain.py -q`
  - Expected: FAIL because the current implementation has one base URL/key/model and no error-classified chain.

- [ ] **Step 3: Implement the provider adapter and chain**
  - Keep the existing OpenAI-compatible HTTP boundary so Gemini and Groq share request construction.
  - Classify authentication/configuration, quota/rate-limit, transient, invalid-schema, and safety refusal outcomes; honor retry metadata where available; use bounded retries and in-process cooldown state.
  - Parse and validate `{reply, actions}` before returning; never let provider prose bypass `guards.preflight`.
  - Keep execution in `chat.py` after the chain returns; attach one request/correlation ID to logs and trace metadata.
  - Return a truthful degraded read-only response or deterministic action fallback when both providers fail.

- [ ] **Step 4: Run provider, API, hallucination, and security tests**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_provider_chain.py backend/tests/test_api.py backend/tests/test_hallucination_guards.py backend/tests/test_security.py -q`
  - Expected: PASS with no duplicate mutation and no unsupported success claim.

- [ ] **Step 5: Commit**
  - Commit: `feat: add Gemini Groq provider failover`

---

### Task 5: Capture verified, opt-in, redacted teacher traces

**Files:**
- Create: `backend/app/services/traces.py`
- Create: `backend/tests/test_traces.py`
- Create: `backend/alembic/versions/0007_training_traces.py`
- Modify: `backend/app/models.py`
- Modify: `backend/app/services/chat.py`
- Modify: `backend/app/routers/users.py` or a new privacy router
- Modify: `backend/app/config.py`
- Create: `training/README.md`

**Interfaces:**
- Consumes: teacher proposal/provider metadata, `guards.preflight` output, confirmation/cancellation result, executed receipt, undo/correction outcome, and per-user consent.
- Produces: `record_verified_trace(...) -> None`, `redact_trace(trace: dict) -> dict`, `export_training_traces(...) -> manifest`, and user-controlled consent/delete endpoints; no trace is eligible unless the backend outcome is labeled verified.

- [ ] **Step 1: Write trace privacy and lifecycle tests**
  - Consent is off by default; no trace row is written for an opted-out user.
  - Export replaces names, emails, tokens, device identifiers, and internal IDs with stable dataset placeholders.
  - Pending, rejected, cancelled, failed, corrected, and successful actions receive distinct labels; only verified outcomes can enter the positive training set.
  - Raw traces expire after 90 days, deletion removes raw and derived rows, and export contains no credentials or private identifiers.
  - A cross-user request cannot read, export, or delete another user's traces.

- [ ] **Step 2: Run trace tests and verify they fail**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_traces.py -q`
  - Expected: FAIL because no consent, trace model, redactor, or export exists.

- [ ] **Step 3: Implement the minimal trace model/service and chat integration**
  - Add opt-in consent/version/timestamp fields and trace rows containing sanitized input/context, teacher proposal, normalized actions, confirmation result, receipt, undo/correction label, provider metadata, retention deadline, and eligibility status.
  - Redact before export, keep raw content private, and make deletion/revocation auditable without logging message text.
  - Call trace capture only after the chat lifecycle has a verified outcome; never allow trace persistence to block or roll back the user’s already-completed planner mutation.
  - Add a manual/local export command that writes to a caller-provided private directory and produces a manifest/checksum.

- [ ] **Step 4: Run trace, API, and security tests**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_traces.py backend/tests/test_api.py backend/tests/test_security.py -q`
  - Expected: PASS; existing chat behavior remains unchanged when tracing is disabled.

- [ ] **Step 5: Document consent/privacy policy inputs and commit**
  - Commit: `feat: add opt-in verified training traces`

---

### Task 6: Add local 3B-first QLoRA training, replay, evaluation, and shadow mode

**Files:**
- Create: `training/export_traces.py`
- Create: `training/make_shards.py`
- Create: `training/train_qlora.py`
- Create: `training/evaluate_student.py`
- Create: `training/shadow_replay.py`
- Create: `training/requirements.txt`
- Create: `training/README.md`
- Create: `backend/tests/test_student_contract.py`
- Modify: `backend/app/config.py`
- Modify: `backend/app/services/llm.py`
- Modify: `backend/app/services/chat.py`

**Interfaces:**
- Consumes: redacted verified-trace manifest from Task 5, fixed 3B base-model identifier selected after a local benchmark, chronological train/validation/held-out test split, and existing action schema.
- Produces: resumable adapter checkpoints, `evaluate_student(checkpoint, dataset) -> metrics`, `shadow_replay(checkpoint, cases) -> report`, and a backend feature flag that can compare student proposals without execution; student outputs always pass the same guards.

- [ ] **Step 1: Write contract/evaluation tests before training code**
  - Assert shard manifests contain chronological split boundaries, replay examples from older shards, no user identifiers, and deterministic checksums.
  - Assert malformed/unauthorized/ambiguous student output is rejected and cannot mutate data.
  - Assert promotion is refused unless JSON validity and safety-suite metrics are 100%, unsupported success claims are zero, and held-out regression/latency gates pass.
  - Assert shadow mode records comparison only and cannot create, move, delete, or complete a task.

- [ ] **Step 2: Run student contract tests and verify they fail**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests/test_student_contract.py -q`
  - Expected: FAIL because training manifests, evaluator, and student mode do not exist.

- [ ] **Step 3: Implement resumable shard/replay preparation and QLoRA runner**
  - Start with the measured 3B model; allow 5B only as an explicitly benchmarked experiment on the approximately 6 GB GPU.
  - Use fixed seeds, 4-bit quantization, LoRA adapter checkpoints, resume-from-checkpoint, small microbatches/gradient accumulation, and replay sampling from prior shards; never train a shard to isolated convergence without replay.
  - Keep raw datasets/adapters outside Git and record base model, tokenizer, package versions, hardware, seed, shard checksum, and metrics in manifests.

- [ ] **Step 4: Implement held-out evaluator and local shadow replay**
  - Cover normal questions, every allowed action, dates/times, ambiguity, confirmation, destructive requests, malformed output, unsupported requests, prompt injection, and privacy cases.
  - Compare student versus teacher/rules for action schema, guard outcome, execution eligibility, response grounding, latency, and memory use; never execute the student during shadow replay.

- [ ] **Step 5: Add staged runtime flags and promotion checks**
  - Implement `teacher_only`, `student_shadow`, `student_canary`, and `student_primary`; default production to `teacher_only`.
  - Route student failures, invalid JSON, unsupported actions, ambiguity, timeout, or low confidence to teacher then rules as configured; keep guard/execution code shared.
  - Enforce 5%/7-day-or-200-request canary limits, manual promotion, and immediate rollback on guard bypass, unauthorized/duplicate mutation, privacy incident, 10% task/action error increase, or p95 latency regression.

- [ ] **Step 6: Run all student/backend tests and commit**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests -q`
  - Expected: existing backend suite plus student contract tests pass; no student path is enabled by default.
  - Commit: `feat: add offline student training and shadow rollout`

---

### Task 7: Migrate Android auth/session handling and configure a secure production release

**Files:**
- Create: `android/app/src/main/java/com/aiplanner/auth/FirebaseSession.kt` (or the smallest equivalent)
- Modify: `android/app/build.gradle.kts`
- Modify: `android/app/src/main/java/com/aiplanner/data/ApiService.kt`
- Modify: `android/app/src/main/java/com/aiplanner/ui/AuthViewModel.kt`
- Modify: `android/app/src/main/AndroidManifest.xml`
- Modify: `android/app/src/main/res/xml/network_security_config.xml`
- Create: `android/release/README.md`
- Create: `android/release/checksum.ps1`
- Test: `android/app/src/test/` or Gradle test sources for URL/session/config logic

**Interfaces:**
- Consumes: Firebase project configuration, backend migration endpoints, existing `ApiClient`, `SessionStore`, Retrofit authorization interceptor, and Gradle environment-based signing.
- Produces: debug localhost URL versus release HTTPS URL, Firebase token refresh/session persistence, legacy-token compatibility during migration, release cleartext denial, and reproducible signed APK/AAB commands.

- [ ] **Step 1: Write Android configuration/session tests**
  - Assert release builds use a non-cleartext HTTPS URL supplied through a release property/environment value and debug builds retain localhost only for development.
  - Assert refreshed Firebase tokens replace expired tokens before API calls; logout clears both Firebase and backend session state.
  - Assert no provider API key, Firebase service-account credential, or private secret is packaged in resources/assets/build output.

- [ ] **Step 2: Run the Android tests/checks and verify they fail against localhost/cleartext configuration**
  - Run: `cd android; .\gradlew.bat testDebugUnitTest`
  - Run secret scan only after a build exists.
  - Expected: configuration tests fail until release URL/session wiring is changed; no real secret is present after implementation.

- [ ] **Step 3: Implement staged Firebase client auth and backend token selection**
  - Add only the Firebase Android Auth dependency/config required for email/password sign-in and token refresh.
  - Preserve the legacy login path until the Firebase-capable release and backend migration coverage are verified; do not delete existing session handling prematurely.
  - Keep the Retrofit API surface and internal user ID semantics stable; Firebase ID tokens are sent only to the backend, never provider APIs.

- [ ] **Step 4: Separate debug and release network/signing configuration**
  - Replace the default public/release URL with a Gradle property or environment-provided HTTPS API URL; prevent a release build from silently falling back to `127.0.0.1`.
  - Disable cleartext in release manifest/network security config while retaining debug-only local HTTP.
  - Require `AI_PLANNER_KEYSTORE`, `AI_PLANNER_KEYSTORE_PASSWORD`, `AI_PLANNER_KEY_ALIAS`, and `AI_PLANNER_KEY_PASSWORD` for release signing; fail the build rather than emit an unsigned or debug-signed production artifact.

- [ ] **Step 5: Verify the original signing identity and protect/back up it**
  - Inspect the existing keystore locally without printing passwords, record alias/certificate SHA-256 fingerprint in private operator documentation, and verify the package name remains `com.aiplanner`.
  - Back up the keystore and passwords in a password manager plus an encrypted offline copy; never add them to Git, Cloud Run, GitHub Actions logs, or the website.
  - If the original key is unavailable, stop before release because an APK signed with a new key cannot update existing installs.

- [ ] **Step 6: Build and locally verify signed artifacts**
  - Run: `cd android; .\gradlew.bat clean assembleRelease bundleRelease`
  - Run: `Get-FileHash app\build\outputs\apk\release\app-release.apk -Algorithm SHA256`
  - Verify APK signature, package/version metadata, HTTPS URL, no cleartext release permission, and update installation over the existing signed APK on the reference device.
  - Commit: `feat: configure Firebase-capable HTTPS release build`

---

### Task 8: Create the Cloudflare Pages/GitHub Releases public distribution surface

**Files:**
- Create: `website/index.html`
- Create: `website/privacy.html`
- Create: `website/install.html`
- Create: `website/changelog.html`
- Create: `website/status.html`
- Create: `website/_headers`
- Create: `website/_redirects`
- Create: `scripts/publish-release.ps1`
- Create: `scripts/validate-website.mjs`
- Modify: `README.md`
- Create: `docs/release-checklist.md`

**Interfaces:**
- Consumes: signed APK, SHA-256 checksum, GitHub Release URL, public API hostname, privacy/consent behavior, supported Android target, and truthful free-tier limitations.
- Produces: a static Cloudflare Pages site with no secrets, direct GitHub Releases download links, install/update guidance, privacy policy, permissions/alarm/battery disclosures, status/limitations, and release checklist.

- [ ] **Step 1: Write static-content validation checks**
  - Assert website links point to the intended GitHub release/API/privacy pages, use HTTPS, contain no API keys or service credentials, and clearly state that no Play Store distribution is used.
  - Assert privacy text covers account data, planner/chat data, provider processing, Firebase auth, training opt-in/off, deletion, retention, alarms/notifications, and free-tier availability limitations.

- [ ] **Step 2: Run validation and verify it fails before website exists**
  - Run: `node scripts/validate-website.mjs`
  - Expected: FAIL because the static site and release metadata do not exist.

- [ ] **Step 3: Implement the smallest static website and release script**
  - Use static HTML/CSS only; do not embed backend/provider credentials or collect passwords/payment details.
  - Make `publish-release.ps1` accept explicit version, APK path, checksum path, GitHub repository/release URL, and API URL; refuse missing files or unexpected package/signature metadata.
  - Include direct-install warnings, update-over-existing-install guidance, exact-alarm/notification/battery behavior, support/contact path, and a visible “free services may pause/change” limitation.

- [ ] **Step 4: Validate the site and publish only after artifact verification**
  - Run: `node scripts/validate-website.mjs`
  - Verify Cloudflare Pages preview and GitHub Release links in a browser; do not publish until the release checksum and signature match.
  - Commit: `feat: add public APK website and release metadata`

---

### Task 9: Deploy, migrate, verify, back up, and hand off the production release

**Files:**
- Modify: `docs/release-checklist.md`
- Modify: `README.md`
- Create: `docs/operations/runbook.md`
- Create: `docs/operations/restore-test.md`
- Create: `docs/operations/manual-intervention.md`
- Create: `scripts/production-smoke.ps1`

**Interfaces:**
- Consumes: all previous tasks, Cloud Run/Neon/Firebase/Cloudflare/GitHub project credentials supplied through interactive provider login or secret stores, and the protected release keystore.
- Produces: a reachable HTTPS backend, migrated data, signed public APK, tested auth/provider fallback, tested backup restore, documented rollback, and operator alerts/beep protocol.

- [ ] **Step 1: Run the complete local verification gate before cloud actions**
  - Run: `backend\venv\Scripts\python.exe -m pytest backend/tests -q`
  - Run: `cd android; .\gradlew.bat testDebugUnitTest assembleDebug`
  - Run: website validator and secret scans.
  - Expected: all tests pass; no cloud deployment occurs if this gate fails.

- [ ] **Step 2: Create/configure only the legitimate primary projects**
  - Use the main operator profile/account as the default for Cloud Run, Neon/Prisma, Firebase, Cloudflare Pages/DNS, Gemini, Groq, and GitHub.
  - Use another Chrome profile only when a service explicitly requires a separate legitimate owner/project for access separation or recovery, never to multiply free quotas; record owner/project mapping privately.
  - Configure billing alerts, maximum Cloud Run instances, request timeout/body limits, CORS, secret references, provider keys, Firebase project ID, and database URL without pasting secrets into chat or source.

- [ ] **Step 3: Deploy the container and apply migrations as a separate controlled step**
  - Build/push the immutable backend image, deploy Cloud Run with conservative scaling, then run `alembic upgrade head` once against the target database from a trusted migration environment.
  - Import the verified SQLite export only after taking a target backup; run `verify_migration.py` and stop on any count/relationship mismatch.
  - Configure the Cloudflare API hostname only after the Cloud Run health endpoint is healthy and safe.

- [ ] **Step 4: Run production smoke tests without exposing user data**
  - Run: `scripts\production-smoke.ps1 -ApiBaseUrl https://<configured-api-host>`
  - Verify HTTPS, health, registration/login/migration, Firebase token `/users/me`, task CRUD, chat read-only fallback, risky-action confirmation, cancel, undo, ownership isolation, provider Gemini success, simulated Gemini failure→Groq, both-provider failure→rules/fail-closed, and no duplicate mutation.
  - Verify Cloud Run logs contain correlation IDs but no passwords, tokens, provider keys, raw chat traces, or full authorization headers.

- [ ] **Step 5: Perform backup/restore and rollback drills**
  - Export encrypted PostgreSQL backup, restore into a separate database, run schema/count/ownership verification, and record RPO/RTO evidence.
  - Roll back provider mode to rules, auth mode to legacy bridge, backend image to the previous revision, and student mode to `teacher_only`; verify each switch without an APK rebuild.
  - Record the exact manual intervention point; beep once for three seconds only when a human action is genuinely required, never for ordinary retries.

- [ ] **Step 6: Install and test the signed release on devices**
  - Install/update the signed APK on the reference OPPO and at least one other Android API/OEM combination.
  - Test login migration, Planner, Dashboard, Chat, confirmation/undo, alarms, notification permission, exact-alarm permission, reboot resync, force-stop, Doze/idle, battery restrictions, back navigation, and HTTPS certificate validation.
  - Human-check ringtone loudness and document OEM-specific limitations.

- [ ] **Step 7: Publish the release and final operator handoff**
  - Publish the APK and SHA-256 checksum to GitHub Releases, deploy Cloudflare Pages, verify download/update links, and retain the AAB privately as an archival artifact.
  - Update README status from historical/local development to the verified production state, including the exact release version, API hostname class, rollback mode, and known free-tier limitations.
  - Beep twice after all tests, backup/restore evidence, release publication, and website verification pass.
  - Commit: `docs: publish production operations and release evidence`

---

## Self-review against the approved spec

- **Intent/goals:** Tasks 1–9 cover laptop-free Cloud Run runtime, PostgreSQL, Firebase preservation, provider failover, local student path, signed distribution, backups, monitoring, and rollback.
- **Non-goals/anti-goals:** Global constraints and Task 9 explicitly prevent Play Store dependency, quota evasion, secrets in clients, online weight updates, unsafe student execution, and false zero-risk claims.
- **Authentication migration:** Task 2 preserves data and Task 3 preserves internal IDs, dual auth, strict linking, fallback/reset, and retirement gates.
- **Provider chain:** Task 4 covers Gemini→Groq→rules, classified errors, cooldowns, schema validation, correlation IDs, and no duplicate mutations.
- **Trace/student design:** Tasks 5–6 cover opt-in redaction/retention/deletion, verified outcomes, resumable replay training, held-out evaluation, shadow/canary/primary flags, and rollback.
- **Release/distribution:** Tasks 7–8 cover HTTPS-only release configuration, Firebase client session, original signing key, APK/AAB, checksums, GitHub Releases, Cloudflare Pages, privacy, and Android permission guidance.
- **Backups/operations:** Tasks 2 and 9 cover encrypted export, restore verification, migration checkpoints, immutable images, manual rollback, and operator intervention.
- **Known builder decisions:** Exact regions, model IDs, database project, Firebase project, student base model/hyperparameters, and branding are intentionally selected during Task 9/account inventory or the Task 6 hardware benchmark; none alter the safety boundaries.

No production deployment, cloud account creation, provider-key setup, Firebase project change, or code implementation is part of this plan-writing task.
