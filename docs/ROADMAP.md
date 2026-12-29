# Implementation roadmap

The consolidation audit is milestone M0. M1 onward is the recommended order and requires approval before implementation. This sequence narrows the linked product roadmap into changes that can be reviewed and verified independently. See [Requirements](REQUIREMENTS.md) for product outcomes and [Progress](PROGRESS.md) for statuses.

## M0 — Establish the baseline

- **Objective and changes** — Inventory the MVP, record feature ownership and compatibility boundaries, establish a reproducible baseline, and schedule reliability work.
- **Affected code and dependencies** — Read the existing tree and linked strategy. Use isolated build and test environments. Deliver documentation.
- **Acceptance and automated tests** — Document the current and target architectures, risks, preserved workflows, measured baseline, and implementation gates. Run the existing suite and syntax checks.
- **Manual verification** — Build the source packages where possible and render a representative project through the existing application. Record environment limits.
- **Migration, risk, and rollback** — No data migration. Keep all existing source and data. Documentation can be reverted independently.
- **Done when** — The requested audit, decisions, test evidence, and ordered plan are available, with verification limits recorded.

## M1 — Characterize the current queue and upgrades

- **Objective and changes** — Add fixtures for supported queue versions and capture the observable manager, worker, and submitter contracts. Establish a restore rehearsal and deterministic renderer fault hooks.
- **Affected code and dependencies** — Existing integration tests, the synthetic Blender executable, historical schema fixtures, and migration documentation. Depends on M0. The source versions in scope are the [0.2.0 and 0.2.6 manager layouts](TESTING.md#queue-compatibility-baseline).
- **Acceptance and automated tests** — Exercise a legacy queue with paused, completed and interrupted work, external frame references, and settings. Verify current startup twice, output preservation, normal rendering of missing work, and restoration from a complete backup. Characterize legacy PNG claims, test/full promotion, and restart behavior.
- **Manual verification** — Restore a disposable backup under another data path. Check queue state, external-path expectations, and worker reconnection. Record the compatibility matrix.
- **Migration, risk, and rollback** — Use synthetic data with existing schema shapes. Fixtures must avoid encoding test-only behavior or recording credentials. Test changes can be reverted independently.
- **Done when** — Test fixtures and documented upgrade/restore steps work from every declared source version.

## M2 — Centralize state and version persistence

- **Objective and changes** — Move legal queue transitions and schema evolution into manager-owned modules. Add durable task identity and attempt relationships behind existing API responses.
- **Affected code and dependencies** — `serve_manager`, queue handlers, render loop, schema and startup recovery. Depends on M1.
- **Acceptance and automated tests** — Use a transition table with rejected races and illegal operations. Upgrade legacy jobs without changing order, batch boundaries, review state, or valid rendered output. Exercise migration interruption, restart, and duplicate startup.
- **Manual verification** — Walk through test submission, promotion, pause, reassign, retry, review and deletion on a migrated copy.
- **Migration, risk, and rollback** — Take a complete stopped-queue backup. Prefer an additive transactional migration with explicit schema version checks. Restore the backup before using an older binary if reverse compatibility is unproven. Account for job files and external outputs separately.
- **Done when** — One service controls legal transitions and current API/UI tests and upgrade fixtures pass on the new persistence path.

## M3 — Fence publication in one complete workflow

- **Objective and changes** — Route a single-frame Blender job and Color Bars equivalent through durable lease ownership, attempt-specific staging and recoverable publication. Pin acceptance to the current grant and validated frame.
- **Affected code and dependencies** — `Broker`, worker routes, single-frame execution, artifact storage and recovery. Depends on M2 and [decision 002](decisions/002-execution-and-publication.md).
- **Acceptance and automated tests** — Inject manager death and worker expiry during upload, staging, file replacement, and journal finalization. Replay old and duplicate submissions, reject corrupt results, and prove that the correct file count, contents, and terminal state survive each interruption.
- **Manual verification** — Run one real Blender job with a remote helper and stop the worker or manager in flight. Inspect canonical files, retry behavior, and history.
- **Migration, risk, and rollback** — Preserve the wire format for declared supported workers and keep frame references readable. Drain work before changing publisher versions. Preserve the journal and reconcile before migration or restore. Roll back from the stopped-queue backup.
- **Done when** — The complete release workflow passes the publication and restart matrix, including stale overwrite prevention.

## M4 — Extend recovery to batches and disconnected workers

- **Objective and changes** — Bring local and remote batches onto the same execution and publication policy. Define bounded offline behavior and automatic retry for unfinished, independently renderable frames.
- **Affected code and dependencies** — Batch and fallback paths, renderer marker handling, retry classification, and worker reconnect. Depends on M3.
- **Acceptance and automated tests** — Terminate workers partway through batches, expire a pinned assignment, interrupt the manager, and reconnect with eligible replacements. Preserve already verified bytes, stop retries for deterministic errors, and verify timed-out or repeated acknowledgments do not overwrite output. Cover cancel, reassign, and drain.
- **Manual verification** — Run mixed-platform Blender batch rendering with controlled disconnection and a temporarily unavailable destination. Review errors and recovery.
- **Migration, risk, and rollback** — Preserve task range, frame step and timing history for migrated jobs. Define which versions can resume an in-flight batch. Drain if rollback crosses that boundary and restore a validated backup.
- **Done when** — Supported single and batch workflows meet the reliable-core exit criterion under documented interruption cases.

## M5a — Stabilize renderer and worker contracts

- **Objective and changes** — Define versioned capability and execution interfaces. Migrate Blender and Color Bars behind them.
- **Affected code and dependencies** — Adapter loader, worker negotiation, renderer-specific preflight and progress, and the Blender submitter. Depends on M4.
- **Acceptance and automated tests** — Exercise old/new manager and worker pairs, malformed or incompatible capabilities, adapter conformance, process failure, and output validation. Keep Blender-specific knowledge outside the scheduler.
- **Manual verification** — Validate real Blender versions on each claimed platform, including linked assets, an available GPU backend, and OpenEXR sequences.
- **Migration, risk, and rollback** — Keep the v2 adapter and existing Blender/PNG protocol through the declared compatibility window. Treat plugin code as trusted. Keep the legacy contract available until the new path meets parity.
- **Done when** — Both existing adapters pass conformance, supported Blender platforms pass integration tests, and the contracts are documented.

## M5b — Pilot After Effects

- **Objective and changes** — Add a first-party submitter and adapter that can preflight and render supported compositions through the same scheduler.
- **Affected code and dependencies** — New adapter and submitter, OS and application requirements, and sequence verification. Depends on M5a and access to supported After Effects installations.
- **Acceptance and automated tests** — Exercise capability matching, unsupported OS/version exclusion, renderer abort and failure, output validation, and temporal-workload constraints. Validate commands against a controlled executable in CI.
- **Manual verification** — Render on representative macOS and Windows installations. Confirm licensing, background session requirements, fonts/plugins, and footage behavior before publishing support.
- **Migration, risk, and rollback** — Opt in on a separate pilot queue while one renderer per queue is supported. Preserve Blender queue data. Disable the pilot integration independently if licensing or render equivalence remains unresolved.
- **Done when** — The same scheduler completes both first-party workflows on their claimed platforms and the After Effects support matrix is documented.

## M6 — Ship managed and verified shared storage

- **Objective and changes** — Provide managed project/dependency manifests alongside shared-path mappings. Add verified transfer and caching incrementally. Consider adaptive dispatch only after measuring the current fixed-chunk baseline.
- **Affected code and dependencies** — Submission, asset mapping, worker downloads/caches, and storage-facing adapter hooks. Depends on M4 recovery and M5a capability contracts.
- **Acceptance and automated tests** — Prove resumable and verified transfer, bounded storage, interrupted cleanup safety, deterministic path resolution and permissions for shared assets. Ensure equivalent content can be reused without changing job snapshots.
- **Manual verification** — Render on mixed OS installations with a NAS and in a separate no-NAS farm. Test disconnected storage, read-only destinations, and cross-platform asset references.
- **Migration, risk, and rollback** — Preserve legacy job sidecars and mappings. Keep referenced blobs pinned during migration. Fall back to the existing shared workflow for newly submitted jobs only where the compatibility policy permits.
- **Done when** — New shared and managed jobs pass the test matrix without per-job OS path setup and survive supported failure cases.

## M7 — Secure onboarding, upgrades, and workstation controls

- **Objective and changes** — Add a guided first render, secure discovery/pairing with manual fallback, drain-before-update, and supported backup/restore. Apply consistent worker availability controls.
- **Affected code and dependencies** — Pairing, team listener, manager auth, launchers, dashboard, installers and updates. Depends on M4 and M6 for the promised workflows.
- **Acceptance and automated tests** — Cover token lifetime, rotation, revocation, role and filesystem scope, discovery trust boundaries, installer startup, preserved settings, and safe updates with work in flight.
- **Manual verification** — A creative unfamiliar with queuetie completes onboarding and a distributed render. Verify macOS, Windows, and Linux installation and upgrade on real systems.
- **Migration, risk, and rollback** — Document mixed-version pairing behavior, preserve existing identities where safe, and explain re-pairing when security policy changes. Allow restore from a known-good installer and compatible backup.
- **Done when** — Installation, secure pairing, drain, and restoration work on the published support matrix.

## M8 — Consolidate studio workflows and prepare an open-source release

- **Objective and changes** — Validate the studio access model and capacity. Add studio controls that solve verified workflow gaps in separate slices, starting with role scope and workstation availability. Use release evidence to approve later dependencies, notifications, or grouping.
- **Affected code and dependencies** — Studio gateway, manager role policy, scheduler controls, documentation, release workflows and licensing. Depends on M7 and stable core contracts.
- **Acceptance and automated tests** — Verify role isolation, scheduling fairness within documented rules, load targets, recovery under pressure, and build reproducibility. Review dependencies and license compatibility. Document the API, contribution process and support matrix.
- **Manual verification** — Run the producer/artist studio workflow, verify release artifacts independently, and resolve critical beta findings.
- **Migration, risk, and rollback** — Stage changes and roll out to disposable or opt-in farms first. Keep stable deployments on a compatible version through verified backup/restore. Publication and repository visibility require owner authorization.
- **Done when** — The release is independently installable and maintainable with supported workflows demonstrated and open-source release approval recorded.


## Worker and desktop follow-ups

- **Resilient connections (approved, acceptance open)** — Separate queue identity
  from current endpoints and reuse existing certificate trust for automatic LAN
  recovery. Include already-stale saved connections, interface changes without
  restart, team and standalone clients, migration and revoked/stale ownership
  checks. See [decision 013](decisions/013-resilient-connections.md),
  [Testing](TESTING.md#resilient-queue-connections) and Progress. Keep this M7
  follow-up open until physical macOS/Windows/Linux network and upgrade checks pass.

- **Worker controls** — Implemented in the home-visit preview. Group Wake-on-LAN, restart worker, restart queuetie,
  and keep-awake controls under each worker. Wake uses a configured sending
  host on the worker's LAN. Restart drains the current assignment and uses
  the worker or app supervisor to come back online. Keep awake holds a power
  assertion only while rendering and releases it on completion, failure,
  cancellation, or exit. Verify permissions, interrupted jobs, existing
  workers, and actual sleep and wake on supported machines.
- **Desktop lifecycle** — Implemented in the desktop preview. Close the macOS window to the menu bar and the
  Windows window to the notification area. Keep explicit Quit and Show
  Dashboard actions. Make login startup opt-in and start it without opening
  the browser. Verify close, quit, reopen, login startup, and active work
  for both native launchers.
- **VPN and deferred delivery** — Implemented in the home-visit preview. Require a verified, self-contained packed
  project before dispatch. Store frames in a worker-selected durable local
  folder for later upload or transfer. Show rendered and delivered progress
  independently. Preserve the staged frames across reconnects and restarts.
  The manager validates the attempt and frame contents before publishing.
  Test a disconnected run, repeat transfer, and a late attempt after
  reassignment.

## Product and dashboard overhaul

The [product audit and delivery order](PRODUCT-UX.md) define the audience
walkthroughs and acceptance criteria for progressive disclosure and graphical
operation. The dashboard work builds on the existing manager contracts and
keeps the reliability and platform gates above. [Progress](PROGRESS.md) tracks
the verified slices and remaining work.

## Super Smart task sizing

Use the [Super Smart handoff](SUPER_SMART.md) for the approved manager-owned milestone. Keep the queue default off while checking output preservation, worker calibration, performance against regular Smart, and the dashboard and Blender workflows. Track evidence and remaining acceptance checks in [Progress](PROGRESS.md).

## Preview render jobs (approved, acceptance open)

Render the selected Blender animation range at draft quality from the add-on
or dashboard. Include queue-wide editable/custom presets, independently relative
or fixed resolution and samples, Cycles and Eevee, versioned sibling `_prev`
folders, and separate full-quality promotion. Preserve source files, production
outputs, existing workflows and recovery guarantees. See [decision 014](decisions/014-preview-render-jobs.md).
Keep this milestone open until the preview checks in Testing pass on the
supported platform and Blender matrix.
