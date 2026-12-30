# 017 — Serialize desktop startup and distinguish liveness from dispatch readiness

Status: Implemented candidate; native platform verification open.

## Evidence and decision

The Windows log shows a second supervisor failing to acquire the existing
supervisor's OS lock. Earlier logs show `/health` returning 503 while the manager
still serves local and team requests. Existing probes discard that response and
fall back to `/workers`, whose notification writes could also fail while SQLite
is busy. The Windows window lacks a single-instance gate.

Use a per-session, per-port named Windows mutex and reopen event. A repeated
foreground launch activates the existing window; background starts reuse it.
Keep the gate for the app's entire lifetime, including when hidden in the tray.
Guard the Start action while a child is starting or responding. The installed
startup rehearsal launches foreground/background duplicates and verifies the
original child and window survive, reopen, and stop normally.

Treat a valid `/health` ready boolean as liveness on both HTTP 200 and 503. Keep
strict ready checks for upgrade acceptance. Do not query worker/presence routes
as a fallback startup check. The desktop supervisor retries a contended OS lock
for at most twenty seconds, attaches when the existing dashboard responds, and
can acquire the lock if its owner exits during the wait. An unresponsive live
owner produces a bounded actionable message rather than an uncaught traceback.
No automatic process killing or deletion of lock files, databases or journals.

## Compatibility and migration

No queue schema, render/publication or pairing changes. `ManagerInUseError`
remains a `RuntimeError` subtype, preserving existing lock callers' contract.
The OS lock remains the authority and is automatically reusable after a killed
owner; a file remaining on disk does not indicate a stale held lock.

Install the matching Windows Setup to receive the new native window and base
supervisor. A manager-only online update cannot replace those installed files.
Existing native updater layout and upgrade/rollback checks still apply. Keep
queues and outputs in place; no re-pairing or queue reset is required.

Remaining acceptance: actual Windows installed Start/Stop, rapid launches, tray
reopen and interrupted startup; macOS/Linux launcher regressions; preserved
frames across child/supervisor loss. Do not claim OS-specific checks from mocks.
