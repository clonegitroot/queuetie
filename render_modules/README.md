# Renderer adapters

An adapter is a trusted Python module installed on the manager and its workers.
Set `QUEUETIE_RENDERER_MODULE` to its import name. Use the same module on every
host in that queue. Blender is the default. Color Bars is an independent,
self-contained reference implementation.

## API version 2

- Set `MODULE_ID`, `DISPLAY_NAME`, `API_VERSION = 2`,
  `PROJECT_FILENAME`, `DEFAULT_EXECUTABLE`, `DEVICES`, and `FORMATS`.
  Each format maps to an extension and its file signature. Include PNG for
  test renders and dashboard previews. Declare `SUPPORTS_SHARED_ASSETS` only
  if the adapter understands the Blender shared-mapping payload.
- Implement `executable_version` and `default_device`. The manager matches
  worker module IDs and compares renderer versions where known.
- Implement `validate_project(path)` and raise `ValueError` on invalid
  submissions. The manager and worker stash the uploaded bytes at
  `PROJECT_FILENAME`. The generic submitter sends the selected module ID.
- Implement `render_args` and `batch_args` as argument arrays, with no shell.
  Render files to the supplied scratch folder as `frame_NNNN.<ext>`. In batch
  mode, atomically publish a `frame_NNNN.json` marker after that frame is
  closed. Include `seconds` and `destination` in the marker. When requested,
  also produce a PNG preview for any non-PNG format.
- Implement `valid_frame`, `destination_args`, `inspection_command`, and
  `preview_command`. The manager uses the inspection command to obtain the
  canonical output path for remote single frames. The preview command writes
  a PNG for non-PNG outputs. For PNG-only adapters it is unused.

The manager controls scheduling, staging, cancellation, delivery, and
retries. Do not write to the final delivery location from the renderer.
See `colorbars.py` for the smallest end-to-end example and `blender.py`
for external assets and OpenEXR preview handling.
