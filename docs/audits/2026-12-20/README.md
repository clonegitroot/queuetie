# queuetie product and engineering assessment

20 December 2026 · Static review of the development workspace on macOS

**Prioritize trust in the result.** A designer needs to know which queue they are controlling, whether the render is usable and what to do when something goes wrong. The manager already protects individual frame writes carefully. The weaker points are later, when the dashboard reports delivery and the user accepts work. Keep the product structure and fix those gaps first.

## Scope and confidence

The workspace has no Git metadata. Its revision and local changes cannot be identified. The version in [updates.py](../../../updates.py#L13), Blender manifest and Mac bundle is 0.4.14. [Progress](../../PROGRESS.md#L3) records a 0.4.17 publication. The local additive migration in queue_storage.py lines 58–70 incorporates the repair described under 0.4.15 in Progress. Version labels alone cannot date this source. These findings apply to these files only.

| File | SHA-256 at review |
|---|---|
| queuetie.py | df613ce82cecad254a64fc67f0ed0c5ec19e28c89a64cf36206166996b38d81c |
| dashboard.html | 54013434c829f55bb087250eb1796115fddf25bef86096b5036c59bc409890cf |

I read the main workflow, selected integration and launcher paths, tests, design guidance and the existing [Board image](../../screenshots/queue-board.jpg). That image predates the current card structure. Mobile judgments come from CSS and JavaScript. No app, tests, benchmarks, builds or live queues were run or accessed. This is a sampled review. Runtime reliability, physical touch, visual fit, throughput, platform parity and deployment security remain unverified.

## Scorecard

Scores reflect the design and code evidence. 5 means strong safeguards across the sampled path, 4 means sound with localized gaps, 3 means meaningful unresolved risks, 2 means a central promise can fail and 1 means the capability is largely absent. These are judgments, not measurements.

| Area | /5 | Assessment |
|---|---:|---|
| Interface | 4 | Clear stages, full-width titles and shared controls. A few secondary actions fall below the design target. |
| Workflow and onboarding | 3 | Guided setup and sample renders are strong. Failed refreshes and stale messages can misdirect people. |
| Delivery and recovery | 2 | Durable receipts and guarded writes are valuable. Acceptance can still certify a broken output. |
| Backend and scheduling | 4 | Central transitions, worker leases and typed attempt states are solid. Expensive work shares a write lock with renewals. |
| Performance design | 3 | Incremental UI work helps. Refresh cost still grows with historical jobs and frames. |
| Access and privacy | 3 | Server role checks and TLS options exist. Queue context can leak across the same browser session. |
| Integrations | 4 | Adapter validation, Blender preflight and snapshot checks are clear. Ambiguous submissions still need manual reconciliation. |
| Maintainability and tests | 3 | Valuable interruption cases exist. Dashboard tests can diverge from production behavior. |

## Findings in priority order

“Confirmed” means a specific path follows from the source. “Risk” describes a possible outcome that depends on timing, scale or environment. Design judgments are recommendations.

### 1. High · Confirmed · An unusable frame can pass review

After a valid render, replace a delivered PNG with an empty file at the same path. The acceptance check sees a regular file and permits Finished. A missing file does trigger a conflict. The existing test covers removal and restoration, leaving replacement unchecked.

The queue also counts preview and reference names as frames. A published grant suppresses rerendering even when the share is offline. That protects against duplicate work, but a full progress bar describes publication history, not current availability.

**Recommendation.** Keep publication history intact. Distinguish published, unavailable and changed outputs. Verify the actual output against the stored identity where available and validate changed or legacy files with the renderer. Require review of replacements even when the new image decodes. Avoid full sequence reads on every poll. Show the frame number and offer reconnect, restore or intentional requeue. Never overwrite an unknown file automatically.

**Evidence.** [Frame checks](../../../queuetie.py#L180), [publication](../../../queuetie.py#L546), [frame listing](../../../queuetie.py#L259), [acceptance](../../../queuetie.py#L4729), [Blender validation](../../../render_modules/blender.py#L29), [existing test](../../../tests/test_delivery_review.py#L35). Keep the intentional manual “Mark finished” path separate from acceptance.

### 2. High · Confirmed · Notification rows can belong to the previous queue

Two independent managers can both issue event 7. After switching from A to B, the dashboard resets the cursor and preferences but reuses the row by number. Its message and click handler still refer to A. Clicking can mark B’s event 7 read while trying to open A’s job. A previous project name can stay visible under B. This is a browser state issue. The source does not establish a server authorization bypass.

Reused rows also retain the original relative time. “Just now” can remain indefinitely while the row survives.

**Recommendation.** Reset rows, pending toasts and open detail state when the active queue changes. Key rows and system alert tags by queue and event. Bind actions to the active queue and refresh timestamps independently.

**Evidence.** [Per-database IDs](../../../notifications.py#L6), [switch handling](../../../dashboard.html#L1635), [click handler and timestamp](../../../dashboard.html#L4961), [row reuse](../../../dashboard.html#L5082), [member updates](../../../queuetie.py#L3971).

### 3. High · Risk · Large requeues compete with active workers

Requeue starts an immediate SQLite write transaction before copying the snapshot tree and validating retained frames. The PNG validator reads compressed content. A slow share or a long sequence can hold the writer while unrelated workers need it to renew or submit. Normal leases last 20 seconds. The lock overlap is explicit. Actual expiry or lost time was not measured.

**Recommendation.** Prepare and verify in an isolated folder outside the write transaction. Inside a short transaction, recheck the original job, destination and retained identities before committing the replacement. Handle cancellation and abandoned preparation safely. Preserve the existing publication fences.

**Evidence.** [Requeue](../../../queuetie.py#L4808), [retention](../../../queuetie.py#L202), [PNG reader](../../../render_modules/png.py#L24), [lease transaction](../../../queuetie.py#L3035), [lease duration](../../../lan.py#L38).

### 4. Medium · Confirmed · An unavailable queue can look like first use

If workers load but the first jobs request fails, its catch shows a retry message and continues. With the initial empty jobs array and eligible setup preferences, onboarding can open on an existing farm. This tells a returning operator to configure a system that may already be working.

**Recommendation.** Treat loading, unavailable and successfully empty as distinct states. Only consume the first-run decision after a successful jobs response for this queue. Preserve the last successful view with its age during later outages.

**Evidence.** [Polling and setup](../../../dashboard.html#L4818), [setup branches](../../../dashboard.html#L4489).

### 5. Medium · Risk · Late replies can repaint the wrong queue

The workstation request checks a revision. Jobs, workers, forecast and notification responses lack equivalent checks. A slow response from A can arrive after switching to B. The independent notification timer can also overlap itself. This is separate from row reuse and needs delayed-response testing.

**Recommendation.** Use one queue revision across requests. Reject outdated responses before applying state and prevent old controls acting during a switch. Serialize notification refreshes. Apply the same guard to error messages.

**Evidence.** [Switch](../../../dashboard.html#L1694), [jobs](../../../dashboard.html#L4195), [poll](../../../dashboard.html#L4771), [notifications](../../../dashboard.html#L5202).

### 6. Medium · Risk · Idle refresh cost grows with retained work

The active queue polls again 1.7 seconds after completion. The manager reads all jobs, enumerates frame files per folder and computes estimates. The browser serializes the jobs before deciding to skip rendering. A collapsed completed job still costs work. Separately, the inbox can return up to 1,000 retained events every four seconds.

**Recommendation.** Measure request bytes, filesystem calls and latency by history size first. Cache unchanged completed summaries with explicit invalidation. Fetch full frame lists on demand and retain the existing API for older clients. Keep delivery verification separate from progress refresh.

**Evidence.** [Jobs endpoint](../../../queuetie.py#L3853), [render comparison](../../../dashboard.html#L4024), [poll cadence](../../../dashboard.html#L4847), [inbox](../../../notifications.py#L51).

### 7. Medium · Risk · A lost submission reply leaves the designer guessing

The Blender add-on correctly warns users to check the queue after an interruption. If the manager committed the job and the reply was lost, retrying creates a new identifier. A duplicate can consume render time or hit an output conflict.

**Recommendation.** First offer a direct way to check recent submissions. For automatic reconciliation, agree a backward-compatible submission ID with the manager, reuse it only for retries of the same request and keep intentional resubmission possible.

**Evidence.** [Add-on upload](../../../addon/__init__.py#L246), [new ID](../../../queuetie.py#L4618), [commit and response](../../../queuetie.py#L4668).

### 8. Medium · Confirmed test gap · The dashboard fixture grants producers too much

Production limits management to artists and administrators. The job card test replaces the function with “anyone except viewer” and exercises an administrator. This fixture cannot establish producer behavior. The server independently restricts producers to priority changes.

**Recommendation.** Exercise the real permission predicate with viewer, producer, artist and admin fixtures. Cover action visibility and manager rejection independently. Reduce reliance on slicing JavaScript between function names.

**Evidence.** [Test fixture](../../../tests/dashboard-workers.test.cjs#L136), [client roles](../../../dashboard.html#L2744), [priority exception](../../../dashboard.html#L3497), [server check](../../../queuetie.py#L3988).

## Product and architecture decisions

- **Keep Board and List.** The Board image makes work stages easy to scan. The current CSS gives titles the whole width and mobile users one full stage per swipe. Preserve that. Put the reason and next action first on blocked cards. A deliberate pause and a failed render currently share the attention filter. Keep both findable, but distinguish “Paused by choice” from “Needs repair” when the cause is known. See [filters](../../../dashboard.html#L4031) and [mobile layout](../../../design-system.css#L358).
- **Keep setup short.** Solo setup skips team and server work. Carry that principle into the [Blender dialog](../../../addon/__init__.py#L134). With queue defaults enabled, show the effective task setting if known and reveal per-job scheduling choices on override. Avoid presenting a disabled tuning control as a required decision.
- **Tighten accessibility.** Keyboard reordering and restored focus are worth keeping. The notification dismiss control allows a 36 px minimum width against the [44 px target](../../DESIGN_SYSTEM.md#L28). Give it a 44 px square hit area and name the affected event for screen readers. Use a refreshable, accessible timestamp. See [styles](../../../dashboard.html#L663) and [reordering](../../../dashboard.html#L2771). Actual hit boxes, zoom and focus order remain unverified.
- **Preserve manager ownership.** [State transitions](../../../queue_state.py#L47) and [lease conditions](../../../queue_storage.py#L184) constrain stale writes. [Recovery](../../../queuetie.py#L2711) checks staged identity. Existing [restart and replay cases](../../../tests/test_farm.py#L979) are valuable. Keep scheduling changes separate from the delivery fixes. Static analysis cannot establish a speed advantage for Super Smart.
- **Keep trust visible.** [Invites](../../../queuetie.py#L3403) expire and can use TLS. [Manual pairing](../../../dashboard.html#L1097) warns about HTTP. Show the actual transport beside the connected queue and before sharing an invitation. A connected indicator alone says nothing about encryption. This review did not evaluate a live network.
- **Keep renderer and platform boundaries.** The [adapter contract](../../../render_modules/__init__.py#L58), [After Effects package checks](../../../render_modules/after_effects.py#L66) and [verified asset handling](../../../verified_assets.py#L24) are useful seams. Windows already guards overlapping [health refreshes](../../../packaging/windows/Workstation.cs#L450). Reuse that discipline in the dashboard. The manager and dashboard each exceed 5,000 lines. Extract queue context and delivery verification as focused units when touching them. A rewrite would add migration risk.
- **Resolve source identity before packaging.** Record revision, local changes and generated versions together. Keep the [release checks](../../RELEASING.md) and [studio manifest validation](../../../studio_update.py#L84). Avoid changing versions solely to match historical documentation.

## Recommended roadmap

These are proposed follow-up checks. None were executed. Take one milestone at a time and use disposable queues.

| Order | Work | Evidence required to close |
|---|---|---|
| 1 | Verify delivery at acceptance | Missing, zero-byte, truncated, replaced and offline PNG/EXR outputs never silently pass. Restoring the original allows acceptance. Verified frame bytes stay unchanged. |
| 2 | Isolate dashboard state by queue | Give A and B the same event numbers. Delay A’s replies, switch to B, then read and dismiss. Only B’s own event changes. A failed first load never opens setup. |
| 3 | Shorten requeue transactions | Requeue a large snapshot while unrelated workers renew. Measure writer waits and compare against baseline. Interrupt preparation, restart and replay a stale upload. Preserve original bytes and exactly one valid replacement. |
| 4 | Simplify interaction and close role gaps | Verify all four roles, keyboard focus, 200% zoom, reduced motion, phone targets and both themes. Confirm a lost upload reply can be reconciled without a duplicate. |
| 5 | Reduce refresh cost where measured | Compare small and large histories at equal active load. Record response bytes, p95 latency, disk reads and idle CPU. Confirm unchanged history stops driving repeat scans and older clients still work. |

**Decision.** Start with acceptance integrity. It has a clear user consequence, a small existing test to extend and no need to change scheduler policy. Treat the dashboard queue boundary as the next independent priority.
