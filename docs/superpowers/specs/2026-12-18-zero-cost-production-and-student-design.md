# Zero-cost production and student-model design

## Intent

Move AI Planner from laptop/ADB-reverse development to a laptop-free public beta while preserving existing user data, publishing a signed APK through a website and GitHub Releases, and creating a safe path for a locally trained student model to learn from verified teacher behavior.

The chosen runtime stack is:

- Website: Cloudflare Pages
- APK distribution: GitHub Releases, linked from the website
- API: existing FastAPI backend
- API hosting: Google Cloud Run
- Database: Prisma Postgres/Neon PostgreSQL
- Authentication: Firebase Authentication
- HTTPS/DNS: Cloudflare in front of the public website/API as applicable
- Teacher AI providers: Gemini and Groq through the existing OpenAI-compatible boundary
- Student: locally trained 3B-first quantized QLoRA adapter, promoted only after shadow evaluation

## Goals

1. Serve the Android app from a stable HTTPS API URL without USB ADB reverse or a permanently running laptop.
2. Preserve existing custom-JWT users and their planner data during migration to Firebase Authentication.
3. Use a compliant Gemini-to-Groq provider chain with deterministic rule fallback; never expose provider keys to phones.
4. Keep the backend as the authority for validation, confirmation, ownership, execution, receipts, and undo.
5. Train the student in resumable data shards on the laptop, using replay examples to reduce catastrophic forgetting.
6. Release a signed APK/AAB with checksums, protected signing-key procedures, and a public download/privacy page.
7. Make all runtime components replaceable and rollbackable.

## Non-goals

- No Play Store release or Play Console declarations.
- No quota multiplication by rotating multiple email identities, projects, API keys, or accounts.
- No promise of zero cost, zero risk, lifetime uptime, or unlimited free quota.
- No online weight updates after each conversation.
- No student model allowed to bypass backend guards.
- No foundation model training from scratch.
- No requirement that the laptop remain online for production serving.

## Anti-goals

The system must not:

- use four email accounts to evade provider quotas or service limits;
- put Gemini/Groq/Firebase service credentials in the APK or Git repository;
- train on unverified teacher prose as if it were ground truth;
- promote a student checkpoint based only on training loss;
- silently migrate or delete user accounts/data;
- leave production cleartext HTTP enabled;
- publish the release keystore or its passwords.

## Constraints

- Existing Android client stores the backend-issued JWT and expects `/users`, `/users/login`, and `/users/me`.
- Existing backend authenticates with PBKDF2-HMAC-SHA256 hashes and its own JWTs.
- Firebase requires a server-side Admin SDK/service account for ID-token verification.
- Existing password hashes are custom PBKDF2-HMAC-SHA256 strings; importability into Firebase must be verified before selecting direct password-hash import.
- Existing backend already validates model actions through `guards.preflight`, then performs confirmation/execution/undo in `chat.py`.
- The laptop has approximately 6 GB GPU VRAM; 3B QLoRA is the default student target, with 5B only as an optional measured experiment.
- Free services have quotas, sleep/pause behavior, terms that may change, and no lifetime availability guarantee.

## Approaches considered

### 1. Laptop plus tunnel

Keeps Ollama and FastAPI on the laptop behind a free HTTPS tunnel. It is cheapest and simplest but fails the requirement to free the laptop from production serving and makes uptime dependent on power, internet, and the laptop.

### 2. Free cloud backend with one provider and laptop student

Moves FastAPI/database to cloud but leaves the teacher on one AI provider. It removes the laptop runtime dependency but has a single provider quota/outage failure mode.

### 3. Cloud backend with compliant provider failover and staged local student — chosen

Cloud Run hosts FastAPI, Neon/Prisma Postgres stores data, Firebase handles the identity transition, Cloudflare Pages hosts the website, GitHub Releases hosts APKs, and Gemini/Groq are selected by health/quota/error policy. The student is trained locally in QLoRA shards and deployed only after shadow evaluation, with teacher and rule fallbacks retained.

This is the smallest design that meets the laptop-free goal without making the app depend on a single free AI provider or trusting an unvalidated learned model.

## Runtime architecture

```text
Android APK
  └─ HTTPS ── Cloudflare/API hostname ── Cloud Run FastAPI
                                           ├─ Firebase ID-token verification
                                           ├─ Neon/Prisma PostgreSQL
                                           ├─ provider chain: Gemini → OpenRouter → optional Groq → rules
                                           ├─ student mode: teacher_only/shadow/canary/primary
                                           └─ backend guards → confirmation → execution → undo

Cloudflare Pages website ── links to GitHub Releases APK + SHA-256 + privacy policy
```

Cloud Run must have conservative maximum-instance, request, body-size, timeout, and rate-limit settings. Billing alerts alone do not guarantee a hard spend cap; deployment must be configured to prevent accidental scaling as far as the platform permits and usage must be monitored.

## Authentication migration and data preservation

Use a staged bridge rather than replacing the current JWT flow in one release:

1. Add a stable Firebase identity mapping to the existing `users` table, keyed by Firebase UID.
2. Keep current custom-JWT authentication temporarily so existing Android clients and users continue working.
3. Add a migration/login handoff endpoint that authenticates an existing user with the current email/password, creates or links the Firebase account, and returns a Firebase-compatible session path without changing the user ID or planner rows.
4. Prefer Firebase Admin user import only if the exact existing PBKDF2 format and parameters are supported and verified in a disposable Firebase project. Never upload password hashes without an explicit compatibility test and secure handling.
5. Otherwise require a one-time authenticated password re-entry/reset flow; do not attempt to recover or transmit plaintext passwords.
6. Verify that Firebase email identity is normalized and collision-safe before linking.
7. After migration coverage is measured, make Firebase ID tokens the primary Android auth method and retain a time-bounded legacy-token path for rollback.
8. Remove the legacy auth path only after all supported clients migrate and a backup/rollback checkpoint exists.

The backend must map Firebase UID to the existing internal numeric user ID. All ownership checks continue using the internal user ID.

## AI provider chain

The chain uses one legitimate project/account configuration per provider, not four identities:

1. Gemini primary.
2. OpenRouter fallback.
3. Groq optional when legitimately configured.
4. Deterministic `rule_fallback` for action-capable planner requests when all configured providers fail.
4. For read-only natural-language explanation, return a transparent degraded response rather than claim model success.

Provider selection must distinguish:

- authentication/configuration errors: fail closed and alert; do not rotate endlessly;
- rate-limit/quota errors: honor reset/retry metadata, mark provider cooling down, try the secondary;
- transient 5xx/network/timeouts: bounded retry, then secondary;
- invalid model/schema output: reject, record, and try the secondary once;
- safety refusal or policy refusal: do not bypass the refusal by disguising the request; use safe fallback behavior.

Every provider request is server-side. The app sees only the backend response. Provider keys are stored in Cloud Run secret configuration, never in source, website, APK, or logs. Each response records provider name, model, latency, outcome category, and a non-sensitive request correlation ID.

## Student learning and deployment

The current teacher generates `{reply, actions}`. The backend then validates and normalizes actions, asks for confirmation where needed, executes only allowed changes, and records receipts/undo. Training traces must be based on this verified result, not raw teacher claims.

Trace fields:

- sanitized context and user request;
- teacher proposal;
- normalized action list and guard issues;
- confirmation/cancellation result;
- executed receipt and undo/correction outcome;
- opt-in/retention metadata.

Training flow:

1. Export opt-in, redacted traces locally.
2. Split chronologically into train, validation, and held-out test sets.
3. Train the same 3B quantized base model with QLoRA in resumable shards.
4. Use mostly new examples plus replay samples from prior shards; never train each shard to convergence in isolation.
5. Save adapter/checkpoint metadata and evaluate after every shard.
6. Quantize only a checkpoint that passes schema, action, ambiguity, safety, regression, and latency gates.
7. Deploy student shadow mode first; it cannot execute or replace visible teacher output.
8. Enable a narrow canary for low-risk requests only.
9. Promote to student-primary only with teacher fallback and an instant feature-flag rollback.

Initial mode flags: `teacher_only`, `student_shadow`, `student_canary`, `student_primary`.

Student failure, invalid JSON, unclear task match, unsupported action, latency timeout, or low confidence must route to the teacher or deterministic fallback. Backend guards remain mandatory permanently.

## Release and distribution

1. Build release artifacts with the production HTTPS base URL, not `127.0.0.1`.
2. Disable cleartext traffic for the production variant and retain HTTP only in debug configuration.
3. Verify the release signing key alias, certificate fingerprint, and version metadata.
4. Keep keystore and passwords in a password manager plus an encrypted offline backup; never commit them.
5. Build signed APK and AAB where useful; publish the APK through GitHub Releases with SHA-256 checksum and release notes. The AAB is retained as an archival artifact because no Play Store upload is planned.
6. Website on Cloudflare Pages contains download links, checksum, supported Android version, changelog, privacy policy, terms/contact information, backend status/limitations, and installation/update instructions.
7. No Play Store declarations are required for direct APK distribution, but Android permission behavior and truthful privacy disclosures still apply.
8. Test installation, update over the previous signed APK, login migration, task CRUD, chat, confirmations, undo, alarm permissions, reboot resync, and HTTPS certificate validation on at least the reference OPPO device plus one other Android device/API level.

## Backups and rollback

- Automated encrypted PostgreSQL exports on a schedule, with a documented restore test.
- Versioned application image and environment configuration without secrets.
- Versioned student adapters/checkpoints and dataset manifests stored outside Git when private.
- Database migration backup before auth or schema changes.
- Rollback switches for backend image, auth mode, AI provider mode, and student mode.
- APK release remains signed with the same protected keystore so updates remain installable.

## Acceptance gates

### Production API

- Public HTTPS endpoint is reachable without ADB.
- Cloud Run startup, health, database connectivity, and migrations succeed.
- No provider secret appears in APK, repository, logs, or website.
- Rate limits and maximum-instance controls are active.
- Backup restore is demonstrated.

### Authentication

- Existing user can sign in through the migration path and sees the same planner data.
- Existing user ID and ownership relationships remain unchanged.
- New Firebase-authenticated user can use all supported API operations.
- Legacy rollback path is tested before removal.

### Provider chain

- Gemini success path works.
- Simulated Gemini quota/timeout/5xx routes to Groq.
- Simulated both-provider failure routes safely to deterministic fallback.
- No duplicate mutation occurs during retries.
- Invalid or unsafe model output never reaches execution.

### Student

- Resume-from-checkpoint works.
- Held-out JSON/action/ambiguity/safety tests pass.
- Shadow mode cannot mutate data.
- Canary rollback works without an APK rebuild.
- Teacher fallback remains available.

### Release

- Signed APK installs and updates over the previous signed APK.
- SHA-256 matches the published artifact.
- Production build uses HTTPS and no cleartext traffic.
- Website links resolve to the intended release and policy pages.

## Operational defaults resolved before implementation

The following defaults close the material planning gaps identified by the builder review without changing the selected architecture:

### Student launch and inference

- The first public release is **teacher-only**. Student training is offline and optional; the student is not a launch dependency.
- Student inference is not deployed to Cloud Run until a measured CPU benchmark proves it meets the latency and memory budget. Until then, student checkpoints remain local training artifacts and shadow evaluation runs locally or in a separate non-production environment.
- A student can become primary only after the evaluation and rollback gates below pass; the teacher and deterministic fallback remain available permanently.

### Android and authentication compatibility

- The supported production client is the new Firebase-capable signed APK. Existing custom-JWT clients remain supported during a migration window rather than being force-invalidated.
- Legacy JWT authentication remains enabled for at least 90 days after the first Firebase-capable release and cannot be retired until both conditions hold: at least 98% of active clients seen in the previous 30 days use Firebase tokens, and there are no unresolved migration failures for existing users.
- Firebase identity linking is strict: normalize email addresses consistently, require a verified Firebase email for linking, never auto-merge on a collision, fail closed for duplicate/disabled/deleted/missing identities, and preserve the existing internal numeric user ID.
- Firebase password recovery is the recovery path after migration. Plaintext passwords are never stored, recovered, logged, or sent to the backend. Direct PBKDF2 import is used only if the disposable compatibility test proves exact support; otherwise the user completes a one-time authenticated password re-entry/reset.

### Training-trace privacy and retention

- Trace capture is opt-in and off by default for every user. The consent screen states that messages, planner context, model proposals, and verified outcomes may be used to improve the private student model.
- Before export, redact email addresses, names, tokens, device identifiers, and internal IDs; replace them with stable per-dataset placeholders. Raw traces stay private and are never committed to GitHub or shipped in the APK.
- Raw trace retention defaults to 90 days. A user can revoke consent and request deletion of their raw traces and derived dataset rows. A trained adapter that already contains those examples cannot be surgically unlearned; the affected adapter is retired and a replacement is trained from the remaining eligible dataset before student use resumes.
- No trace is eligible for training until the backend outcome is verified. Cancelled, rejected, corrected, or failed actions are retained only as explicitly labeled negative/safety examples.

### Beta capacity, latency, and cost behavior

- Initial beta limits are 100 registered users, 10 concurrent chat requests, 30 chat requests per user per minute, and a 60-second backend request timeout. These are operational guardrails, not availability guarantees.
- The cost target is zero paid usage. Cloud Run, database, and provider usage must stay within their published free tiers; a billing alert and conservative instance/request limits are required, but neither is treated as a mathematically hard spend cap.
- If the budget alert, provider quotas, or database limits are reached, new AI requests fail transparently with a retry message or deterministic action fallback where safe. Existing task CRUD, confirmation, undo, and local alarms remain usable. No request retries may duplicate a mutation.
- The operator is the project owner using the configured cloud-console alert channel. Provider, billing, backup, and security alerts are retained for review; a triggered cost alert pauses further deployment/traffic until manually checked.

### Safe fallback and idempotency contract

- Deterministic fallback may produce only the action types and narrow intent patterns already covered by the existing rule fallback and guard schema. Unsupported or ambiguous requests fail closed with a truthful explanation and do not mutate data.
- Every chat request receives a server correlation/request ID. Provider retries happen only before execution. Execution occurs once, after guard validation and confirmation, inside the existing transaction/receipt/undo path; replaying a provider response cannot replay a database mutation.
- The provider chain may retry a failed proposal, but it may never retry an already executed action. Any future asynchronous execution must add a durable idempotency key and uniqueness constraint before it is enabled.

### Student evaluation and promotion gates

- The held-out test set is chronological and contains normal chat, each supported action type, ambiguous requests, destructive requests, confirmation flows, malformed output, unsupported requests, and adversarial prompts.
- A checkpoint must achieve 100% valid JSON and 100% guard rejection of invalid/unauthorized actions on the safety suite, zero unsupported success claims, and no regression in the held-out action/ambiguity suite before canary eligibility.
- Canary traffic is limited to low-risk, non-destructive requests and at most 5% of eligible requests for 7 days or 200 requests, whichever is later. Any guard bypass, unauthorized action, duplicate mutation, or material privacy incident causes immediate rollback. A 10% increase in task/action error rate or p95 latency over teacher baseline also rolls back.
- Promotion remains manual. Rollback is a feature/configuration switch and must not require an APK rebuild.

## Builder decisions left open

- Exact Cloud Run region and service hostname.
- Exact Prisma Postgres/Neon account/project and backup destination.
- Firebase project configuration and whether direct hash import is compatible.
- Exact Gemini and Groq models based on current quotas and structured-output behavior.
- Exact student base model and QLoRA hyperparameters after a hardware benchmark.
- Website visual design and public project branding.

These are implementation choices and must be verified against current provider consoles/documentation; they are not reasons to bypass the safety gates above.
