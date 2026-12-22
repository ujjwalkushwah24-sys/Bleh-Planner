# Bleh!! Planner

Bleh!! Planner is an AI-first Android productivity planner. The Android client is
built with Kotlin and Jetpack Compose; the backend is Python/FastAPI with
SQLAlchemy; the AI uses an OpenAI-compatible provider such as server-side
Ollama, Groq, or Gemini.

The app has four primary areas: **Planner · Dashboard · AI Chat · Settings**.
The backend remains the authority for business rules and database mutations:
the LLM proposes structured actions, while the backend validates and executes
only allowed actions.

## Current status — 2026-12-22

- **Product:** Bleh!! Planner
- **Version:** Android v1.3.2, versionCode 6.
- **Physical verification:** clean-built APK freshly installed on the connected
  OPPO CPH2373; login was completed and the app opened AI Chat with Planner,
  Dashboard, AI Chat, and Settings navigation visible.
- **Backend:** FastAPI health endpoint verified; the active local development
  database accepted the demo login after the database-path mismatch was fixed.
- **Ollama:** verified available with `qwen2.5:7b` and `qwen2.5:3b`.
- **Tests:** backend suite last reported 74/74 passing; Android debug build and
  fresh phone installation succeeded.

## Implemented features

- Recursive plans with nested sub-plans, notes, tasks, breadcrumbs, progress
  rollups, cycle protection, and manual create/edit/delete.
- Manual global schedules through **＋ New schedule**; tasks may exist without a
  plan.
- Day/week/month planner views, recurring tasks, status editing, categories,
  dashboard history, charts, and ML completion insights.
- Plan-level and task-level alarms/notifications with inherited settings,
  independent tones, and `setAlarmClock` delivery with permission fallbacks.
- Boot/resync support and check-in delivery using peek-then-ack semantics so a
  notification is not permanently lost before it is posted.
- Contextual AI chat for the whole planner and individual plans, validated
  actions, confirmation for risky changes, and undo support.
- Login/register with JWT persistence, branded dark/pink login UI, true email
  placeholder, and user-facing authentication errors.
- Theme settings, native ringtone selection, notification controls, exact-alarm
  and battery-optimization guidance.

## Architecture

| Layer | Location | Responsibility |
|---|---|---|
| Android UI | `android/app/src/main/java/com/aiplanner/ui/` | Compose screens and view models |
| Android entry point | `android/app/src/main/java/com/aiplanner/MainActivity.kt` | Navigation, session restore, workers, alarms |
| Android networking | `android/app/src/main/java/com/aiplanner/data/ApiService.kt` | Retrofit API and auth client |
| Backend routers | `backend/app/routers/` | HTTP surface and authentication |
| Backend services | `backend/app/services/` | Planner, chat, memory, actions, insights |
| Backend models | `backend/app/models.py` | SQLAlchemy data model |
| Alarm workers | `android/app/src/main/java/com/aiplanner/alarms/` | Boot resync, periodic sync, notifications |

The LLM never writes to the database directly. Proposed actions pass through
backend validation and safety guards before execution.

## Local development

### Backend

Always start the backend from `backend/`. Its default SQLite URL is relative
to the process working directory, so starting it elsewhere can create a second
`planner.db` and make seeded data differ from the served data.

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Adjust .env for the selected LLM provider.
.\venv\Scripts\python.exe seed_demo.py   # optional local demo data
.\venv\Scripts\python.exe run.py          # http://127.0.0.1:8000
```

Health check:

```powershell
curl http://127.0.0.1:8000/health
```

Run backend tests with the project virtual environment:

```powershell
.\venv\Scripts\python.exe -m pytest tests -q
```

### Android

```powershell
cd android
.\gradlew.bat assembleDebug
.\gradlew.bat assembleRelease
.\gradlew.bat bundleRelease
```

Outputs are under `android/app/build/outputs/`. Release artifacts require the
configured signing environment (`AI_PLANNER_KEYSTORE` and related values).

Development phone testing uses:

```powershell
adb reverse tcp:8000 tcp:8000
```

The development BuildConfig URL is `http://127.0.0.1:8000/` for a USB-reversed
physical phone. The Android emulator normally uses `http://10.0.2.2:8000/`.
For Wi-Fi testing, use the laptop's LAN IP and bind the backend to `0.0.0.0`.
These are development configurations only.

## Environment configuration

Copy `backend/.env.example` to `backend/.env` for local development; never
commit real secrets. Local development uses SQLite and may use Ollama on the
laptop. Production uses PostgreSQL and server-side Gemini → OpenRouter → deterministic
rules; Groq is an optional later fallback. Phones never receive provider keys or run Ollama.

Production requires:

- `APP_ENV=production`
- A strong random `JWT_SECRET` of at least 48 characters
- PostgreSQL in `DATABASE_URL` rather than local SQLite
- Explicit production `CORS_ORIGINS` (wildcard CORS is rejected)
- `GEMINI_API_KEY` and `OPENROUTER_API_KEY` supplied through the host's secret settings; `GROQ_API_KEY` is optional
- `FIREBASE_PROJECT_ID` and a server-side Firebase credential JSON secret or host identity
- `STUDENT_MODE=teacher_only` for the first release
- Conservative `RATE_LIMIT_PER_MINUTE`, beta limits, and `LOG_LEVEL`

## Production requirements

The current laptop backend, SQLite database, Ollama process, and ADB reverse
bridge are for development/testing. A public release uses:

1. FastAPI in the `backend/Dockerfile` on a managed HTTPS container host such as
   Render when Google Cloud billing is unavailable, with conservative limits.
   Cloud Run remains a compatible alternative if billing is later enabled.
2. Neon/Prisma PostgreSQL, encrypted backups, monitoring, and health checks.
3. Gemini → OpenRouter → deterministic fallback configured only on the backend; Groq can be added later as an optional provider.
4. Alembic migrations run explicitly from a trusted release environment before
   traffic is enabled; production startup does not call `create_all`.
5. A release APK/AAB with `AI_PLANNER_BASE_URL` set to the HTTPS API domain and
   development cleartext endpoints disabled.
6. Direct APK distribution through GitHub Releases and the Cloudflare Pages
   website; no Play Store upload is planned.
7. A privacy policy that truthfully describes Firebase Authentication, planner
   and chat data, provider processing, optional training traces, alarms,
   notifications, battery guidance, retention, deletion, and free-tier limits.
8. The release keystore and password backed up securely outside Git.
9. The release checklist and operations runbook in
   `docs/release-checklist.md` and `docs/operations/runbook.md` are followed.

### Production migration commands

Run these from `backend/` with secrets supplied through the deployment
environment, not source files:

```powershell
.\\venv\\Scripts\\python.exe -m alembic upgrade head
.\\venv\\Scripts\\python.exe scripts\\verify_migration.py --database-url $env:DATABASE_URL
```

The health response intentionally reports only service/database state. It does
not expose provider URLs, model names, API keys, Firebase credentials, or JWT
secrets.

## Android-wide compatibility target

Production support is intended for supported Android phones, not only OPPO or
ColorOS. The app must use Android platform-compatible APIs and handle missing
notification permission, missing exact-alarm permission, Doze, reboot, force-
stop behavior, and OEM battery restrictions gracefully. WorkManager and boot
resync are fallbacks, not guarantees against every OEM policy. The release
validation matrix must include multiple Android API levels and at least one
non-OPPO OEM, with clear in-app battery guidance.

## Four-workstream plan

Complete these workstreams in order before adding UI animation:

1. **Production backend** — public HTTPS FastAPI deployment, PostgreSQL,
   production secrets, explicit CORS, monitoring/backups, and server-side
   Ollama or hosted LLM. Verify login, sync, chat, check-ins, and resync using
   the production domain.
2. **Release preparation** — clean-build and verify the signed APK/AAB, back up
   the keystore, publish checksum/release metadata through GitHub Releases, and
   link the verified artifact from Cloudflare Pages. No Play Store distribution
   is planned.
3. **Testing** — full post-login walkthrough of Planner, Dashboard, AI Chat,
   schedules, alarms, notifications, themes, and back navigation; then test
   reboot, force-stop, Doze, long-idle, battery restrictions, and multiple OEMs.
   Human-check ringtone loudness.
4. **Environment cleanup** — remove the accidental `android/planner.db` after
   preserving required demo data, make `DATABASE_URL` absolute or always start
   from `backend/`, and keep screenshots/UI dumps/temp artifacts out of runtime
   data and release packages.

After all four workstreams pass, add restrained, fun, interactive Compose
animations. Animations must respect reduced-motion preferences, remain optional
and nonessential, preserve responsiveness, and be tested on low-end and
high-refresh devices.

## Known development limitations

- USB development login and synchronization require the backend running and
  `adb reverse` active.
- Public users cannot use the laptop's `127.0.0.1`; production requires HTTPS.
- OEM battery policies can delay background work even when the app uses the
  correct Android APIs; this requires cross-device testing and user guidance.
- Ringtone loudness still requires human hearing verification.

## Security baseline

The project includes JWT authentication, PBKDF2 password hashing, ownership
checks, input validation, rate limiting, explicit CORS, security headers,
validated chat actions, confirmation for risky actions, undo records, and
non-debuggable signed release configuration. Re-run security and dependency
checks before public release; do not treat local development verification as a
production security certification.

## Tech stack

Kotlin · Jetpack Compose · Retrofit/OkHttp · AlarmManager · WorkManager ·
Python · FastAPI · SQLAlchemy · PostgreSQL/SQLite · scikit-learn ·
Ollama/Groq/Gemini
