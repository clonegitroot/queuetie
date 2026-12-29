# 014 — Preview render jobs and queue presets

Status: Implemented candidate; platform acceptance open.

## Decision

Preview is a distinct job mode using the existing manager scheduler, grants,
receipts and publisher. It renders the requested range and step. A per-job
`preview.json` sidecar stores validated quality settings and the original
production output. Blender applies quality overrides in memory; the snapshot
remains unchanged. The adapter handles Cycles global and view-layer sample
limits and Eevee render samples. Adaptive sampling and denoising remain enabled
as configured by the scene. Cycles samples are a maximum when adaptive sampling
is enabled.

Resolution and samples independently use relative percentages or fixed values.
Relative resolution scales the scene's effective width and height, including
its saved output percentage. Fixed resolution supplies width and height at
100 percent. Values round to whole dimensions/sample counts, subject to Blender
property limits. Presets live in `preview-presets.json` in the manager queue.
The built-in initial choices are Half, Quarter and Quick draft. Saving settings
copies them into the job, so preset changes never mutate existing work. UI
preset edits use an expected snapshot to reject concurrent lost updates.

The manager reserves sibling `_prev`, `_prev_02`, etc. directories with exclusive
mkdir. Filename prefixes are preserved within the new directory. A failed
submission can leave an empty reserved directory; keeping it is safe and avoids
reusing another request's destination. Retries reuse their job's destination.
Mapped project-share outputs must keep the sibling directory within the mapped
share; choose an output subfolder when the production folder is the share root.

Compositor File Output nodes are muted in memory for previews. Only the main
render output passes through managed publication. This avoids direct writes
outside the draft folder without inventing unmanaged pass delivery semantics.
Full-quality promotion uses a separate job with the original snapshot and
production destination. Preview frames are never retained into it. Creating a
preview or promoting it does not cancel the source job.

## Compatibility and migration

Worker protocol 2 gains the optional `preview_renders` capability. Legacy workers
remain eligible for ordinary jobs and cannot claim preview assignments. Preview
assignments use `mode=preview` and validated `assets.preview` metadata. The
optional metadata is carried through the existing adapter `assets` argument;
asset remapping is skipped when it contains quality settings only. Other
renderers retain their existing contract and reject preview submission.

No SQLite schema change or existing-job rewrite. Update the manager, Blender
extension and workers used for previews together. Before rollback, finish or
remove preview jobs from the queue, preserve external outputs, and take a
stopped-queue backup: older managers do not understand preview settings. Shared
preset and preview sidecars must be included in queue backups. No release or
installed runtime replacement is part of this milestone.

## Evidence

See the preview milestone in Progress and `tests/test_preview.py`. Blender 5.2.3
on macOS rendered Cycles and Eevee in single and batch adapter paths. Native
Windows/Linux and minimum supported Blender 4.5 acceptance remain open.
