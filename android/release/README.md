# Android release procedure

This project distributes the APK through GitHub Releases and the project website; it is not published through Google Play.

## Required operator inputs

Set these only in the local shell or a password manager-backed build environment. Never commit them, paste them into chat, or put them in Cloud Run/GitHub logs:

- `AI_PLANNER_RELEASE_URL` — the public FastAPI URL, including `https://`.
- `AI_PLANNER_KEYSTORE` — path to the existing `release.keystore`.
- `AI_PLANNER_KEYSTORE_PASSWORD`
- `AI_PLANNER_KEY_ALIAS`
- `AI_PLANNER_KEY_PASSWORD`

The release build fails if any value is missing, if the URL is not HTTPS, or if the keystore path is not a file. Debug builds continue to use the local development URL and debug-only local cleartext policy.

## Build

From this directory:

```powershell
$env:AI_PLANNER_RELEASE_URL = "https://api.example.invalid/"
$env:AI_PLANNER_KEYSTORE = "C:\secure\ai-planner\release.keystore"
$env:AI_PLANNER_KEYSTORE_PASSWORD = "<retrieve-from-password-manager>"
$env:AI_PLANNER_KEY_ALIAS = "<retrieve-from-password-manager>"
$env:AI_PLANNER_KEY_PASSWORD = "<retrieve-from-password-manager>"

.\gradlew.bat clean assembleRelease bundleRelease
.\release\checksum.ps1 -ApkPath .\app\build\outputs\apk\release\app-release.apk
```

Replace the example URL and placeholders with real operator values. Do not save secrets in `gradle.properties`, source files, the repository, or release notes.

## Verification before publishing

1. Confirm the package is `com.aiplanner` and the version is the intended release version.
2. Confirm the release artifact contains the HTTPS API URL, not `127.0.0.1`, `localhost`, or a LAN address.
3. Confirm the release manifest denies cleartext traffic.
4. Verify the APK signature and certificate SHA-256 fingerprint with `apksigner` or Android Studio.
5. Install over an existing APK signed with the same original key; never test an update with a newly generated key.
6. Publish the APK and checksum together in the GitHub Release.
7. Back up the keystore and passwords in a password manager and an encrypted offline copy before publishing.

The backend remains teacher-only at launch. Gemini and Groq keys stay server-side in Cloud Run secrets; neither key belongs in this APK.
