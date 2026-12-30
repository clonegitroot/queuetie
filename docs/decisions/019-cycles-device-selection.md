# 019 · Cycles device selection and worker upgrades

Implemented locally. Native Windows acceptance remains open.

## Decision

The saved Cycles scene determines whether the job requests CPU, GPU or Auto. Auto requires GPU. Blender workers advertise `device_policy: true`. The manager checks this both at dispatch and at claim. A signed-in job operator can authorize a temporary switch on a waiting job. The manager sends only the device class and a probe refresh flag. Blender owns the backend choice.

The previous Windows preferences path accepted any set containing a GPU, including a checked CPU. An older worker can also ignore an override. The new manager therefore requires the capability for all Blender assignments, including previews and non-Cycles scenes, because it cannot reliably identify the engine before the worker loads the saved file. Other integrations retain their existing contract.

## Recovery

Record failed selection per job, worker and device class. Retry after 30 seconds or on a manual check and give the original class priority. A temporary override uses one frame per lane per dispatch. This costs a scene reload but avoids starting a long batch on a temporary device. After successful recovery a future outage requires fresh consent. Normal Smart and fixed batches retain their existing boundaries.

A worker reports selection separately from path-tracing evidence. A contradictory report blocks delivery. If Blender omits the diagnostic, show selected and retain the explicit scene and backend checks. A generic render error still follows the renderer error path.

## Migration

Drain work and update Blender workers first, then update the manager. Keep existing pairings. Older workers can connect but cannot claim Blender jobs until updated. Startup adds three job fields and a device_issues table in the existing migration transaction. Existing jobs start without an override. No scene, preference file or published frame needs conversion. Before reverting to older software, drain the queue and remove temporary overrides by letting original-device work resume. An older manager cannot enforce these controls.
