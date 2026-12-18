# AI Planner public beta release checklist

This release uses the user-selected zero-cost service layout:

| Component | Service |
|---|---|
| Website | Cloudflare Pages |
| APK hosting | GitHub Releases |
| Backend | FastAPI |
| Backend hosting | Google Cloud Run |
| Database | Prisma Postgres/Neon |
| Authentication | Firebase Authentication |
| HTTPS | Cloudflare |
| AI APIs | Gemini primary, OpenRouter fallback, Groq optional |

## Local gate

- [ ] `backend\venv\Scripts\python.exe -m pytest backend/tests -q`
- [ ] Fresh Alembic database reaches `head`; `alembic check` reports no drift.
- [ ] `cd android; .\gradlew.bat testDebugUnitTest assembleDebug`
- [ ] Release URL is a real HTTPS hostname, not localhost, a LAN IP, or a tunnel intended only for development.
- [ ] Release signing variables are supplied from protected local storage.
- [ ] Existing keystore alias and certificate SHA-256 fingerprint are recorded privately.
- [ ] `clean assembleRelease bundleRelease` succeeds.
- [ ] APK signature, package `com.aiplanner`, version, HTTPS URL, and cleartext policy are inspected.
- [ ] APK SHA-256 sidecar is generated.
- [ ] No secrets, Firebase service-account JSON, provider keys, keystore, debug databases, or logs are in the website/release files.

## Cloud configuration

- [ ] Connect the FastAPI container to a managed HTTPS host; use Render's free Docker service when GCP billing is unavailable, or Cloud Run when billing is enabled.
- [ ] Create one Neon/Prisma Postgres database and keep the connection string in host secret settings, not source or chat.
- [ ] Configure one Firebase project for Authentication and obtain only the client configuration needed by the Android build; keep Admin credentials server-side.
- [ ] Configure one Gemini key and one OpenRouter key for the backend; Groq remains optional until legitimately configured. Do not rotate identities or projects to evade quotas.
- [ ] Deploy FastAPI to the selected host with the non-root container, bounded scaling, 60-second request timeout, and 10-request chat concurrency.
- [ ] Set CORS to the real website/API origins only; never use `*` in production.
- [ ] Apply Alembic migrations as a separate controlled step.
- [ ] Export the local SQLite database, take a target backup, import only after row-count/foreign-key/checksum validation, and preserve numeric user IDs.
- [ ] Configure Cloudflare DNS/proxy only after the selected host's health endpoint is healthy.
- [ ] Configure Cloudflare Pages from the `website/` directory.

## Authentication migration

- [ ] Verify existing accounts can be linked to Firebase UIDs without changing numeric internal IDs.
- [ ] Require verified email and fail closed on duplicate, disabled, deleted, missing, or ambiguous identities.
- [ ] Keep legacy JWT enabled for at least 90 days after the Firebase-capable release.
- [ ] Do not retire legacy JWT until 98% of active clients in the previous 30 days use Firebase tokens and no migration failures remain.
- [ ] Do not import or transmit plaintext passwords.

## AI safety and failover

- [ ] Gemini is attempted first.
- [ ] OpenRouter takes over for eligible rate-limit, quota, timeout, network, transient, or provider-outage conditions; Groq is optional when configured.
- [ ] Authentication/configuration errors fail closed and do not rotate identities.
- [ ] Provider retries happen before planner execution only.
- [ ] Deterministic fallback is narrow and guarded; unsupported/ambiguous actions produce no mutation.
- [ ] Provider keys are absent from the APK, website, logs, health endpoint, and model output.
- [ ] Student remains `teacher_only` at public launch; shadow/canary promotion is a separate manual decision.

## Public distribution

- [ ] Upload the signed APK and `.sha256` file to the GitHub Release.
- [ ] Update `website/release-manifest.json` using `scripts/publish-release.ps1` only after the GitHub URLs exist.
- [ ] Run `node scripts/validate-website.mjs website` and require success.
- [ ] Preview Cloudflare Pages and verify every download/privacy/status link.
- [ ] Publish the Cloudflare Pages site only after checksum and signature match.
- [ ] State clearly that direct APK distribution is not Google Play and that free services may pause, rate-limit, change, or disappear.

## Device acceptance

- [ ] Install the release APK on the reference OPPO device.
- [ ] Install over the previous APK signed by the original key.
- [ ] Register/login, restore session, create/update/delete a task, schedule an alarm, use AI chat, confirm a mutation, and undo it.
- [ ] Verify reboot resync, force-stop, Doze/idle, notification permission, exact-alarm access, battery restrictions, and OEM behavior.
- [ ] Verify Gemini → OpenRouter failover with controlled backend tests; add Groq coverage only after its key is configured, without exposing real keys.
- [ ] Verify public HTTPS health/auth/chat smoke tests without logging user data.

## Stop conditions

Stop publication and roll back if any secret appears in a public artifact, a release cannot update the existing package, an identity collision occurs, a provider proposal bypasses guards, a duplicate mutation occurs, or the backend/database backup cannot be restored.
