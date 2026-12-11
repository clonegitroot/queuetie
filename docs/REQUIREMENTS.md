# Product and engineering requirements

These are intended outcomes for queuetie. Current implementation evidence is tracked in the [audit](AUDIT.md) and [progress log](PROGRESS.md).

| ID | Requirement | Evidence needed |
| --- | --- | --- |
| R1 | A creative can install, create or join a farm, and complete a test render with minimal setup. Desktop and dedicated-manager deployment use the same core. | First-run walkthrough on supported platforms, including secure pairing and a distributed test render. |
| R2 | A single authority coordinates jobs. Authorized compatible workers request work when available. Worker loss or manager restart preserves verified frames and permits unfinished work to resume automatically within policy. | Recovery matrix in [Testing](TESTING.md) with actual interruption, terminal state, and preserved output assertions. |
| R3 | Publish only validated outputs from an authorized attempt. Expired, canceled, duplicate or superseded attempts cannot overwrite the authoritative result. Surface missing or unusable output. | Replay and interruption tests verify the resulting bytes and state at the publication boundary. |
| R4 | An identifiable project snapshot and preflight information accompany submission. Mixed-platform workers can render with managed or shared assets. A shared job declares which dependencies can still change. | Blender and After Effects scenario tests with a managed job, shared paths, and actionable missing dependency and permission failures. |
| R5 | Expose queue progress, blockers, priorities, and workstation controls understandable to artists and producers. Worker resource ownership stays with its operator. | Queue and workstation walkthrough with an unavailable machine, a changed priority, and a drain or pause. |
| R6 | Version and document integration contracts. Blender and After Effects use the same scheduler, and a supported integration can be added without editing it. Run executables only across an explicit trust boundary. | Reference adapter conformance and real applications on supported platforms. |
| R7 | Keep the default installation local-first. Authorize and revoke network access, encrypt network traffic carrying credentials and project data in supported secure deployments, and scope operations by role. Keep sensitive data private. | Auth and role tests, certificate and credential checks, documented trust assumptions, and a deployment review before public release. |
| R8 | Preserve usable queues, history, settings, and output during upgrades. Back up and restore through a supported operator workflow. Declare minimum compatible clients and data versions for migrations. | Upgrade and restore tests from supported source versions with a disposable copy and verified output. |
| R9 | Keep idle resource use low and protect responsiveness during renders and file transfers. Set measured capacity targets before adding infrastructure. | Reproducible benchmarks and recorded environments for startup, idle usage, assignment, large queues, and recovery. |
| R10 | Everyday setup, submission, monitoring and delivery are graphical. Scope is explicit and technical controls are available on demand. | Walk through the [designer, producer and technical operator acceptance scenarios](PRODUCT-UX.md#acceptance-by-audience). |

The required platform matrix is macOS, Windows, and Linux for applicable core workflows. Each rendering integration declares its own operating systems, application versions, engine capabilities, and frame-splitting limits. A manager may also run on a worker host. If the sole manager is unavailable, workers can operate only within an explicitly bounded offline policy and no new work is assigned.

SQLite journal mode, API versioning mechanisms, renderer process protocols, discovery protocols, and exact performance budgets are technical choices subject to validation. See [decisions](decisions/README.md).
