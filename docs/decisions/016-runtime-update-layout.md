# 016 — Match online update packages to native installations

Status: Implemented hotfix candidate; native Windows install acceptance open.

## Problem and evidence

Native Mac/Windows/Linux packages ship `studio_update.py` with four standalone
required files: `design-system.css`, `notification-icon.png`,
`notification-worker.js` and `notifications.py`. The manager-only ZIP removed
those files, embedded their contents, and rewrote its own updater's required-file
list. Upgrading from a downloaded runtime therefore worked in the prior rehearsal,
while the same package failed in an installed native app with “This update package
has an unexpected layout.” Reproduced using the installed Mac updater and the
published 0.6.5 archive, before extraction or live queue writes.

## Decision

Future manager-only packages contain the same canonical files as native installs.
The packager copies source bytes without rewriting the updater, imports or asset
routes. Frozen native 0.6.5 validation must accept each produced archive. The
supervisor regression starts from native source independently of the archive
under test and exercises rejection/rollback, upgrade and restart with preserved
queue and frame contents.

New validators accept either the complete canonical layout or the complete former
embedded layout (including `render_modules/notifications.py` and none of the four
standalone resources). Partial layouts remain invalid. Keep the existing file
allowlist, duplicate/size/count limits, regular-file checks, manifest/schema check,
SHA-256 verification and download trust boundary.

## Compatibility and migration

No queue schema or renderer changes. Native 0.6.5 installations accept the corrected
canonical package through their existing updater. Older embedded-only validators
reject added standalone resources; those installations need a one-time installer
update to receive the new dual-layout validator. Do not silently relax old clients
or replace an already published release asset and its digest.

The schema-3 to schema-4 boundary in 0.6.5 is a separate restriction. An updater
requiring the same queue schema still needs the documented manual upgrade there;
this packaging fix does not bypass migration checks. Back up the stopped queue and
external outputs before manual replacement. Preserve the existing install/queue
when an update is rejected.
