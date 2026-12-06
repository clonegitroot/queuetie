# MVP audit

## Scope and evidence

The M0 audit reviewed the unversioned 0.2.8 source tree, pipeline configuration, packaging and deployment inputs, tests, and product documentation against the [shared strategy](https://chatgpt.com/s/t_6b1557511d508191a0127f2d54964893). The local workspace is a source snapshot without Git metadata. Historical archives, extracted suites and preview bundles were inventoried. Existing queue data and working scenes were excluded from execution and migration testing. This document records the baseline findings. See [Progress](PROGRESS.md) for changes since the audit.

## Component disposition

| Disposition | Component | Evidence and rationale |
| --- | --- | --- |
| Retain | Python, SQLite, native shells, static dashboard | The source build and reference workflows run without external services. Keep the desktop workflows and one web interface. Reconsider the stack only if measurements demonstrate a limitation. |
| Retain | Blender add-on, test/full promotion, frame ranges and batches, PNG/OpenEXR, logs and review | `addon/__init__.py`, `render_modules/blender.py`, queue handlers and dashboard already implement the workflow. Preserve scene snapshots, priority/order, review, retry and reassignment, deletion semantics, folder access, and working client entry points. |
| Retain | Worker pull model, pools, aliases, drain, device selection, shared mappings, thumbnails | Implemented by `lan.py`, `Workstation`, `asset_paths.py` and `thumbnails.py`. Protect existing behavior with characterization coverage while extracting boundaries. |
| Refactor | Manager orchestration and worker transport | `queuetie.py` combines schema setup, API handlers, auth, job selection, local execution, and publication. `lan.py` combines a manager broker and a worker client. Extract service boundaries as they are exercised by migration, using the existing entry points. |
| Refactor | Local single-frame, local batch, and remote batch paths | `process_frames`, `process_local_task`, and `process_remote_task` repeat or compose state checks, timing, verification, attempts, and publication. Remote batch creates a batch attempt and frame attempts. Unify ownership and commit semantics before removing legacy paths. |
| Refactor | Renderer and storage boundaries | The v2 adapter is a real contract with two renderers. Adapter selection is process-wide. The generic layers carry Blender fields and invoke Blender for some destination or preview operations. Maintain an adapter compatibility layer and move application-specific preparation behind it. |
| Refactor | UI projections, client submission, and startup configuration | The dashboard polls and groups job results. The handler builds a full job list even before some unrelated routes return. CLI and add-on repeat URL and submission rules. Native launchers and portable scripts have independent startup paths. Extract shared rules only where both call sites can retain their behavior. |
| Replace incrementally | In-memory task ownership as authority, scattered state transitions, presence-only completion | `Broker.assignments` and `job_tasks` are volatile; attempt rows have no durable link to an active grant. State transitions span the handler, scheduler, and startup. Frame markers are used as completion evidence. Introduce durable tasks and grants, one transition policy, and reconciled artifact records. |
| Remove after compatibility checks | Superseded execution branches and obsolete generated copies from the maintained source set | Remove redundant branches only after equivalent behavior is proven. Distinguish source from extracted release and preview artifacts when working in a checkout with history. Preserve all workspace copies, `data/`, and the legacy `queuety.py` entry point during this audit. |

## Risks and verification gaps

| Priority | Risk | Evidence and impact |
| --- | --- | --- |
| P0 | A stale attempt must never take ownership of a published result | Uploads recheck the active token under the broker lock. Final delivery follows a separate path that checks the job state and filesystem marker, without a durable per-frame grant check. Current fencing is useful. Crash, replay, and replacement races across that boundary remain unverified. |
| P0 | Restart restores jobs without durable lease reconciliation | Startup interrupts running attempt rows, requeues rendering jobs, and recovers pending delivery records. Active batches and grants disappear with the manager. The worker keeps at most one scene in temporary storage and drops unacknowledged results on failed delivery. Pinned or remote-only tasks can fail when a worker disappears. |
| P0 | Frame verification and recovery have separate sources of truth | Adapter checks are lightweight, and `unrendered_frames` mostly checks marker existence. A missing external file or invalid image can disagree with queue progress. Existing crash tests check a surviving frame timestamp but do not cover every publication boundary or storage failure. |
| P0 | Network trust and filesystem authority depend on deployment | Loopback grants local admin by default. LAN defaults use shared bearer credentials and HTTP, with TLS and per-worker tokens optional. Team invite sessions are in memory. Files written outside a configured studio output root use manager account permissions. Define and test the approved roots, authorization, transport, role scopes, and revocation behavior before broader exposure. Renderer subprocesses disable Blender auto-execution, but project and adapter inputs still cross a trusted code boundary. |
| P1 | Write lock and polling can grow costly | Frame delivery can copy and sync external output while a SQLite write transaction is open. Active renderer checks open SQLite connections frequently. Queue polling pulls full job state and scans job folders. Measure large job lists, concurrent transfers, and slow storage before tuning. |
| P1 | Startup migration is implicit | `serve_manager` adds columns by inspecting the live schema, then mutates running state and files. There is no explicit data schema version or automated old-queue fixture in the current suite. Verify interrupted upgrades and document a restore-based rollback before changing durable data. |
| P1 | Cross-platform and submission gaps | Shared mapping tests cover platform path strings. Real mixed-platform NAS, SMB permissions, symlink boundaries, UNC behavior, OpenEXR delivery, and failed uploads need independent evidence. Existing preflight is chiefly submission validation and runtime dependency resolution. |
| P2 | Release validation differs by platform | CI includes macOS/Linux farm checks and Windows/installer jobs. The source has no configured Python/JS semantic lint or type gate. Release artifacts and repository licensing are separate from implementation correctness. |

## Roadmap coverage

| Area | Present | Partial or missing |
| --- | --- | --- |
| Product reset | Product and developer docs now have dedicated owners by area. | Confirm performance targets and proposed decisions with the maintainer. |
| Reliable core | Durable job rows, pull dispatch, heartbeats, staged output, startup recovery, and a synthetic adapter. | Durable tasks and generations, explicit state policy, replay and corruption coverage, bounded offline recovery, and fault injection across publication. |
| Renderer integrations | Blender and Color Bars share Python adapter v2. | Versioned worker/manager evolution, structured portable progress, cross-platform Blender validation and After Effects. |
| Storage and efficiency | Uploaded snapshots, shared Blender paths, a one-scene worker cache, bounded preview cache, fixed chunks, timing recommendations. | Managed dependencies and manifests, resumable transfer, verified worker cache limits, and measured resource-aware scheduling. |
| Installation and UX | Desktop and portable bundles, manual links, dashboard controls, update checks, a studio recipe. | Discovery, guided first run, portable backup/restore, safe draining during upgrade, OS trust/signing, and usability validation. |
| Studio and public release | Roles, pools, priority, activity and optional gateway support. | Role scope and security verification, project grouping, availability schedules, dependencies, notifications, stable API, licensing and release evidence. |
