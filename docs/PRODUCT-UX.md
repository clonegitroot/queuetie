# Product and UX overhaul
Use the [queuetie design system](DESIGN_SYSTEM.md) for all user-interface changes.


queuetie makes professional render management approachable while keeping the
controls needed to run a render farm. A normal workflow starts in a creative
app and stays graphical from installation through delivery. Technical detail
appears when the user asks for it or needs it to solve a problem.

## Acceptance by audience

Use the same application and fixture for each walkthrough. Run the default
path with a participant unfamiliar with the software. Record elapsed time,
terminal use, help requests, wrong turns and the final outcome. The action
budgets below are proposed targets for the first usability rehearsal.

| Audience | Scenario | Pass condition |
| --- | --- | --- |
| Designer | Install on a workstation, submit a test render from the creative app, promote it and retrieve the finished frames. | Zero terminal commands and zero manual network or storage configuration for the single-computer default. From a saved compatible scene, submit a test in at most three actions after opening the integration. From the completed job, open the destination in one action when the workstation has access. On a missing asset, identify the asset and find a recovery action from the job. |
| Producer | Open a mixed queue with a running job, a blocked job, a completed job and a paused worker. | Within 30 seconds from opening Queue, identify what needs attention, what is rendering and the available capacity. Change a queued job's priority in at most three actions from its row. Confirm the new priority on the row. Show an ETA only with enough observed progress and render history to support it. |
| Technical operator | Add a second computer, set the renderer and pool, configure wake, and diagnose a disconnected worker. | Pair with one link and zero terminal commands on the normal desktop path. From Workers, reach wake configuration and diagnostics in at most two actions. Distinguish an offline computer, a paused process and a draining worker. Copy useful diagnostic information without including secrets. Find platform-specific prerequisites when queuetie cannot change them itself. |

Across roles, the user must be able to identify the active queue and the
scope of any setting before changing it. Repeat with a viewer account, a
remote queue, a manager-only host, a disconnected manager, and a laptop
viewport. Polling should preserve an open form, its inputs, and keyboard
focus. Review darkness, contrast and focus visibility in both appearances.

## Workflow audit

The dashboard was opened against a disposable local Color Bars manager on
macOS. Queue, Workers and Settings were inspected in the browser. The
remaining platform and deployment findings are based on the source,
[testing scenarios](TESTING.md) and [implementation history](PROGRESS.md).

| Workflow | Finding and direction |
| --- | --- |
| Queue list and board | Filters, grouping and frame progress are in place. The producer's starting point should be the existing Queue, with attention, capacity and useful progress visible together. List should prioritize comparison and ordering. Board should support scanning stages and review. |
| Submit, manage and review | Blender has test/full promotion and previews. The renderer-specific empty state can ask users to run a script. Put a short, app-specific start path in the empty state, then make acceptance, waiting reasons and delivery clear on the job itself. Keep renderer settings in details. |
| Workers and power | The list renderer threw before rows were mounted. Worker labels combined state, transfer, device, version and pool in a single line. Wake was beneath a generic disclosure and used a browser prompt for MAC configuration. Put state and available wake actions on the row and reserve configuration and diagnostics for the disclosure. |
| Pairing and discovery | Pairing instructions start in Workers, with secure options in Settings. Nearby instructions refer to a launcher command. Make pairing by link the visible default and guide users through discovery only when it is available. |
| Queue switching and local participation | The header can switch queues. Saved queues, joining, pause and deferred delivery share the Workers sidebar. Group joining and switching as connections, and label render participation and deferred delivery as actions on this computer. |
| Studio host | Studio rendering permission appears beside the local workstation controls. Move the policy to queue settings and show host identity and rendering state in Workers. Treat QNAP import and infrastructure preparation as an installation handoff when required. |
| Settings and team permissions | The same grid contains queue-wide storage and access settings, local appearance and updates. Group settings by scope and expose frames per task and storage directly under Rendering & files. Keep permission checks on the host. |
| Onboarding | The first-run wizard can guide Blender users through a local or studio path. Make the shortest visible route a successful test render, with pairing, shared folders and studio configuration available when relevant. Rehearse with a new user. |
| Blender and After Effects | Blender has a more developed workbench and test-render path. After Effects remains a pilot with real-application validation open. Test both supported application entry points before claiming parity. |
| Launchers and updates | Native lifecycle and supervised desktop updates have dedicated platform paths. Preserve their setup and rollback behavior. Clarify which installation an update affects and what requires a separate installer. |
| Loading, empty, error and disconnected states | Connection, worker presence and queue refresh are distinct. A client rendering error previously disappeared in polling. Provide visible retry status, keep the last useful snapshot where safe, and explain failed commands next to the relevant action. |
| Backup, migration and logs | Stopped-queue copies and restore rehearsals exist. Finish a graphical backup and validation path, an explicit restore workflow, and a local diagnostic report that can be copied without a terminal. |

## Delivery order

1. Restore worker visibility and retry behavior. Verify mixed availability and read-only access.
2. Establish scope and shared UI conventions in the current navigation. Keep Queue as the production overview, Workers for render computers, and Settings for owned configuration. Keep queue switching in the header.
3. Improve render submission, blockers, review and delivery with the creative integrations and a representative job.
4. Refine production visibility and worker management, then complete onboarding, graphical setup and diagnostics.
5. Exercise the audience scenarios across connection types, permissions and viewport sizes. Update the user guide and release notes from the verified workflows.

Use the current HTML, CSS and JavaScript with shared controls where useful.
Keep queue actions, power commands, authorization and scheduling behind their
existing service interfaces. Track each implementation slice in
[Progress](PROGRESS.md).
