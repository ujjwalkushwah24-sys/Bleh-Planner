# Manual intervention protocol

## Three-second beep

Use one audible three-second beep only when a human must provide an external input that cannot be safely inferred, such as a provider login, Firebase project selection, keystore password, account recovery step, or destructive migration approval.

The operator action must be specific and reversible where possible. Do not ask for credentials in chat. Enter secrets directly into the local provider prompt or protected environment.

## Two-beep completion signal

Use two short beeps only after every release-checklist gate has passed, the public HTTPS smoke tests pass, the backup restore test passes, the signed APK and checksum are verified, and the website/release URLs are live.

A successful local build alone is not completion. Free-tier quota, Cloud Run availability, Firebase migration, database restore, and device acceptance must all be verified first.
