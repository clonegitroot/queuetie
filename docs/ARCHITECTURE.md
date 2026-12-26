# Architecture

## Current implementation

| Boundary | Code and ownership |
| --- | --- |
| Manager and local executor | `queuetie.py` starts the loopback dashboard/API and runs the scheduler under a single-manager lock. `queue_state.py` owns job transitions and queue order. `queue_storage.py` owns schema migration, tasks, and attempts. The scheduler dispatches by priority and queue order to the local renderer and up to 16 remote helpers per job. Once each active job has only its final task running, free executors can start the next compatible job with a distinct output directory. The manager tracks all active job IDs through shutdown, draining and deletion checks. Local rendering can be disabled or used as fallback under existing assignment rules. |
| Worker and broker | `lan.py` contains both the manager-side assignment broker and the standalone worker client. `Workstation` in the manager can run that same worker loop while hosting a local dashboard. Workers advertise renderer, version, backend, formats, platform, and batch support. Presence and live dispatch live in memory. The manager records claims, renewals and per-frame receipts in SQLite for single frames and batches. Worker identity, pool, alias and credential data have separate persistence paths. |
| Interface and submission | `dashboard.html` is a static, framework-free polling client. Native launchers start and configure the Python service and reuse the dashboard. The Blender add-on and `submit.py` post the project as a binary upload to `/jobs`; the add-on adds Blender version and optional asset-mapping inputs. |
| Rendering | `render_modules` imports one trusted Python adapter per queue. The v3 contract covers platform support, project preflight, progress and artifact validation. The v2 adapter path remains available. Blender owns device selection, linked-asset remapping and OpenEXR handling. |
| Storage and delivery | SQLite stores job and settings rows, durable render task identities and attempts, frame measurements, worker controls, credentials, and activity. Job folders hold snapshots, logs, output and asset sidecars, scratch files, and frame markers. A marker can reference an external canonical file. External delivery stages in the destination directory and uses a recovery journal before replacing the target. Thumbnails use a bounded cache. |
| Packaging and deployment | Python standard-library services, plain SQL and JavaScript, Blender/Python launchers, a Swift macOS app and C# Windows UI. Linux ships a portable archive and Debian package. The optional studio deployment uses an authenticated gateway and a single Kubernetes replica with volume reattachment. |

### Wire and data contracts

- Paired HTTPS clients use a shared connection resolver in `lan.py`. A queue UUID
  identifies the queue while saved URLs are replaceable locations. Recovery UDP
  replies are hints; the saved TLS pin verifies the host before credentials are
  sent. An authenticated versioned descriptor supplies the queue identity and
  secure team port. Workstation validates its existing team session separately
  before atomically updating both routes. Interface refresh shares the original
  broker and leases across replacement listeners. See [decision 013](decisions/013-resilient-connections.md).

- Management uses HTTP and JSON under unversioned paths such as `/jobs`, `/workers`, and `/queue-action`. Job uploads are streamed. The loopback listener grants local administrator access, or accepts trusted gateway identity headers when configured. The optional LAN team listener keeps unredeemed invites in memory and stores its port and hashed member credentials in SQLite. Members can reuse their existing dashboard endpoint after a host restart. Local administrators can revoke individual team memberships.
- A team invite without a worker link is redeemed in the browser. The team
  endpoint returns 409 without redeeming it if a workstation requests a worker
  connection. The browser redemption response and worker-enabled invitations
  retain their wire format. Older hosts may still consume the invite when a
  workstation tries to join.
- Worker routes live on a separate listener. Workers claim via `GET /claim`, download snapshots, renew leases, and post individual frames or failure reports. A bearer credential authorizes the worker, while the assignment token and assigned identity authorize the execution. The worker protocol has compatibility defaults for older PNG-only clients. Adapter API v2 is a separate interface.
- Workers that advertise protocol 2 negotiate through the existing capability header. The manager uses the same capability checks during scheduling and claim. Legacy claim routes and assignment fields remain available.
- Job rows use `Queued`, `Rendering`, `Paused`, `Failed`, `Complete`, `Finished`, `Aborted`, and `Canceled` when an active job is replaced. State-changing writes check their allowed source states in the same SQL statement. Startup interrupts running attempts and requeues rendering jobs, applying deferred reassignment if present.
- The task plan uses the existing frame range, step, mode, batch size and eligible machines. Size changes and new capacity trigger replanning at frame boundaries through the existing queue transition and receipt recovery path. The manager records a job's planned frame group in SQLite when it first attempts that task. Retries for a subset of the same group, including remote batch uploads and local fallback, link to that task. Historical attempts that lack plan data retain their recorded frame groups. The worker wire format and dashboard projections continue to use existing frame data.
- The attempt ID is the lease generation and uses the existing opaque token on the wire. The broker binds it to a worker and expiry. A batch uses one generation with a separate durable receipt per frame. A validated upload received under a live lease transfers responsibility for that frame to the manager. Local renderers enter the same receipt path after validating a completed frame. The final publisher checks the generation, receipt and job state before writing.
- The publication journal records the intended stage before copying, then records its identity before atomic replacement. SQLite records each published frame before the journal is removed. Startup completes interrupted publication when the current grant and installed file identity match. It interrupts remaining attempts and requeues work. The scheduler publishes any remaining valid receipts before dispatching only the missing frames under fresh grants. Earlier delivery records survive a temporarily unavailable output folder.
- A worker retains output in its temporary attempt folder while it tries to reconnect under the same lease. The manager owns retry scheduling. Independent frames can be retried on an eligible replacement or locally when the job allows it. A worker or pool assignment stays in force. A reported renderer error stops automatic retries.
- Workers read a downloaded scene snapshot and can resolve embedded references through saved cross-platform shared-root mappings. External dependencies on the share can change independently of the snapshot.

## Recommended target

Retain the Python modular monolith, embedded SQLite, HTTP transport, and shared web dashboard. Keep entry points compatible and introduce ownership boundaries one workflow at a time.

| Boundary | Responsible for |
| --- | --- |
| Manager domain and service | Explicit legal transitions, operator intent, durable attempts and ownership, reconciliation, authorized publication, and stable API projections. |
| Scheduler | Eligibility, priority, and dispatch decisions using generic capability and storage inputs. It does not import Blender or manipulate paths. |
| Execution and adapters | Workers run authorized attempts, stage results, and report progress. Adapters define renderer discovery, preparation, execution, verification, and which work can be split safely. |
| Persistence and storage | Schema migrations, transaction boundaries, project references, and recoverable staged artifacts. Use authoritative attempt identity at publication and retain verified frame identity across retries. |
| HTTP transport and UI | Translate and authorize requests, expose projections, and present controls. Neither computes authoritative job state. |

Workers pull work from the single manager. A task may execute more than once after interruption. Only one authorized publication can become authoritative for a frame. Keep review and control intent explicit while deriving render progress from durable task and artifact state. Maintain the existing local and legacy wire paths as compatibility edges during the transition. See the [decision records](decisions/README.md) for alternatives and constraints.
