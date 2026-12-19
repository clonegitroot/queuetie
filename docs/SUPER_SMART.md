# Super Smart implementation handoff for GPT-6.1 Sol

Build one manager-owned milestone that helps mixed render farms finish sooner by learning where an animation is expensive. Super Smart is an opt-in under Smart task sizing. Artists can set a queue default for future submissions and override it per job in Blender or the dashboard. Estimates explain assignments through an interactive heatmap in expanded job details.

## Baseline and evidence

GitHub resolves [v0.4.14](https://github.com/clonegitroot/queuetie/tree/v0.4.14) to [fa224612d089fd7db638d2020620db46a4a44870](https://github.com/clonegitroot/queuetie/commit/fa224612d089fd7db638d2020620db46a4a44870). The local Queuety folder had no Git metadata when this handoff was prepared. Its source contains the four-frame sampling path and the conservative Smart scheduler. Establish the latest verified release baseline in an isolated checkout, compare the local source files against it, and reconcile local edits before changing dispatch. Preserve the local folder, existing queues and user changes.

Read AGENTS.md and the required project documents, including the design system. Use disposable queues, generated scenes and isolated package builds. Capture regular Smart results before editing dispatch. For each run, record time from job start to last accepted frame, initial sampling time, idle time by worker, scene launches, interruptions and frame checksums. Include setup and delivery in wall time. Record hardware, software versions and cache conditions.

## Settings and compatibility

Keep Smart encoded as batch size −1. Add a separate `super_smart` boolean to jobs and render settings through an idempotent migration in `queue_storage.py`. Existing settings and jobs default to off. In `queue_state.enqueue`, resolve an omitted value from the queue default once. Explicit false overrides true. Queue default edits apply to future submissions.

Extend `/render-settings`, `/jobs`, `/asset-jobs` and the job batch action, including team forwarding and role checks. Apply sizing and toggle changes atomically. Preserve older client and CLI payloads with omitted fields. Advertise capability so Blender can explain when an older manager cannot honor an explicit request.

Reuse `batchControl` in dashboard render settings and per-job controls. In Blender, follow Use queue default and Smart task size. Show Super Smart only under Smart and preserve the saved choice across sizing changes. Suggested help text is “Sample the animation and give heavier sections to faster workers.”

## Production sampling and continuous estimates

Extend `sampling_frames` and `process_tasks` in `queuetie.py`. Plan deterministically from the ordered `job_frames` positions so adjacency and spacing honor frame step. Exclude retained outputs, accepted receipts and active grants when choosing new samples. Keep renderer independence and existing eligibility checks. Use existing scheduling for test jobs, short ranges, one available worker or deferred delivery when analysis cannot improve the split.

Reuse the four existing samples as applicable. Start with up to eight evenly spaced positions including the ends, subject to the budget. The proposed total budget is `min(24, max(4, ceil(eligible_frames * 0.02)))`, capped at available frame positions and including existing samples and calibration pairs. Count unique positions once. Keep the budget stable across retries and restarts. Store the sample plan and phase so resume cannot start repeated rounds.

Group the initial pass per worker when possible. Spend remaining slots on neighbouring pairs, large changes in adjusted timings and wide unmeasured gaps. Allow at most one extra startup pass when its predicted value covers setup and waiting. Dispatch available work promptly while optional samples are pending. Every accepted sample publishes through the regular path and counts toward completion.

Four positions in a 1,449-frame job are 1, 484, 966 and 1,449. Even a denser initial pass can miss a hidden spike. Update nearby estimates from every accepted production frame, including frames outside the sample plan. When enabled mid-render, start with existing valid measurements. Sample unfinished frames only where better information could materially improve assignment. Respect existing grants and published frames. Enabling the option by itself must never reload a scene. Disabling restores Smart for future decisions at safe boundaries.

## Worker calibration and dispatch

Use `frame_measurements` and `smart_seconds`. Prefer comparable history with matching renderer, version, device and render mode. Give old or ambiguous history little weight. Separate scene setup, first-frame warmup, transfer and publication from steady rendering where observable.

Assign adjacent eligible frames to different workers in several regions. Estimate relative speeds using robust median timing ratios. Discount isolated disagreements at scene cuts. Shrink toward equal speeds when pairs disagree or history is sparse, and use regular Smart if the ranking is unreliable. A worker at speed 2 that renders a frame in six seconds establishes 12 seconds of reference work for that frame. Estimate unknown sections from nearby adjusted observations, reduce confidence across wide gaps and preserve sharp boundaries with supporting evidence. Update worker speeds using timings adjusted for expected complexity.

Extend `smart_batches`, `smart_shares` and `SmartAllocation`. Group adjacent eligible frames into runs, consider expensive runs first, and compare finish times using existing work, setup and predicted frame seconds. Predicted seconds are reference work divided by worker speed. Split runs when other workers would otherwise wait, and merge nearby assignments to reduce launches. As a calibration fixture, 120 frames at one reference second and 60 frames at four reference seconds can finish in 120 seconds before startup by assigning the heavy frames to the 2× worker and the light ones to the 1× worker.

Compare candidate plans against Smart for the same eligible workers and use Smart when confidence or predicted savings are insufficient. Preserve pool restrictions, priorities, late joins, early finishers helping long tails and worker loss recovery. Cache section totals and update affected sections as frames publish.

Use adjusted timings in worker ranking, `handoff_offer`, `should_rebalance` and `render_estimate`. Prefer natural handoffs. Interrupt busy workers at safe publication boundaries only with sustained evidence of net savings after setup. Start with three observations per busy worker, a 120-second speed cooldown and net gain greater than both 20% and the largest setup cost. Keep the separate 10% arrival rule. Log the reason and expected gain for redistributions.

Keep manager ownership, attempt fencing and durable receipts authoritative. Move only unfinished frames after safe publication. Rebuild estimates from valid measurements after restart, clear stale predictions on replacement, and retain valid output bytes through retry, pause and disconnect.

## Expanded job details

Extend `job_progress` and `/job-progress` with optional analysis requested by expanded details. Include a revision, frame numbers, estimated relative work, evidence type, confidence, assigned or actual worker, forecast at assignment and actual render seconds. Preserve the original forecast through later estimate updates. Support older responses.

Align the complexity strip and worker track on the same frame axis. Use the existing palette with text labels and patterns or outlines for estimated, measured and unknown regions. Include a legend and compact sampling status. Support hover, tap and keyboard focus. Arrow keys move one frame step, and selection survives refresh. Use a tap-selected detail panel and range zoom on narrow screens. Aggregate dense ranges to screen width, preserve peaks, label aggregate values as ranges and allow drill-down to individual frames without a DOM node for every frame.

## Acceptance and release handoff

- Repeat Smart and Super Smart runs on identical uniform, clustered, alternating and hidden-spike traces. Include a 1,449-frame fixture with heavy frames 362–437, a cut between neighbours, and a fast worker initially assigned a costly frame. Test uncertain history and reversed speeds.
- Use matched hardware and cache conditions. Start with targets of at least 10% lower median wall time on a representative clustered workload and at most 5% regression on uniform work, including analysis and reloads. Report misses and document any tuning.
- Extend `tests/test_farm.py`, `tests/test_lane_policy.py` and `tests/test_smart_costs.py` for stepped ranges, small jobs, inheritance, explicit overrides, live toggling, sample budgets, no duplicated samples, worker loss, restart, stale publication rejection and identical output contents.
- Verify dashboard and Blender submissions, desktop and mobile heatmap interaction, keyboard navigation, long queues and older clients. Exercise a generated Blender animation with two unequal workers where available.
- Run the relevant checks in [Testing](TESTING.md). Update the user guide and record hardware, evidence, migration notes and remaining checks in [Progress](PROGRESS.md). Keep the milestone open while any acceptance item is unverified.
- Roll back behavior by disabling the toggle. Preserve a stopped-queue backup for older binaries. Prepare a reviewed implementation summary for David before any release decision.
