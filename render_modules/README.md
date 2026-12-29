# Renderer adapters

An adapter is a trusted Python module installed on the manager and its workers.
Set `QUEUETIE_RENDERER_MODULE` to its import name. Use the same module on every
host in that queue. Blender is the default. Color Bars is an independent,
self-contained reference implementation. The manager owns scheduling,
leases, retries and final delivery. Renderer commands write only to their
assigned scratch directory.

## API version 3

Blender, Color Bars and the [After Effects pilot](../docs/AFTER_EFFECTS.md)
implement v3. A v3 adapter retains the v2 entry points and adds these
declarations and hooks.

- Set `API_VERSION = 3` and declare `SUPPORTED_PLATFORMS` as a tuple using
  `macos`, `windows` and `linux`. Set `INDEPENDENT_FRAMES` to a boolean.
  An adapter that declares false can submit single-frame jobs.
- Implement `preflight(project, output_format, assets)` to validate the saved
  snapshot, format and optional shared-asset settings. Reject invalid input
  with `ValueError`. The built-in Blender submitter warns about unresolved
  local linked files. Blender checks the mapped paths at execution time.
- Implement `read_progress(folder, frame)`. Return a `FrameProgress` with
  `seconds` and `destination`, or `None` if a complete frame is unavailable.
  The built-in adapters atomically publish and decode the v2 frame marker.
- `valid_frame(path, format)` validates worker uploads and local artifacts.
  Blender checks PNG structure, checksums and pixel-stream length. Its OpenEXR
  check validates single-part scanline headers, dimensions and chunk boundaries.
  Blender decodes OpenEXR previews through its native reader.

The worker announces protocol 2 with its adapter API, renderer, platform,
version, formats, and batch and shared-asset support. The manager returns the
selected protocol in assignments to workers that advertised it. An explicit
unsupported protocol, renderer, adapter API or platform is rejected. Workers
that advertise protocol 2 must match the requested renderer version when a
version is known. The scheduler and claim handler apply the same format, batch
and shared-asset checks. Device reporting describes the worker's render
configuration.

Blender workers advertise `ignore_missing_assets` when they can honor that
opt-in Shared paths setting. Workers that omit it remain eligible for ordinary
jobs. The missing asset override is unavailable for managed and verified
snapshots.

An adapter can require a newer worker protocol with `MIN_WORKER_PROTOCOL` and
restrict advertised versions with `REQUIRED_WORKER_VERSION` or
`WORKER_VERSIONS_BY_PLATFORM`. Jobs still require the selected renderer
version. Adapters that
launch a secondary renderer process can set `ISOLATE_RENDER_PROCESS` to have
the manager and worker terminate the private process group or tree on abort.
The CLI can use `add_submit_arguments(parser)` and
`prepare_submission(options)` to prepare an adapter-specific snapshot. The
latter is a context manager that yields the upload path and query metadata.
For a renderer application that uploads its native file, the optional
`native_submission(params, length)` hook validates metadata and limits
before the upload. It returns a callable that prepares a snapshot from the
staged file. The manager still calls the adapter's preflight before enqueueing.

See the [OpenEXR file layout](https://openexr.com/en/latest/OpenEXRFileLayout.html)
for the scanline structure used in validation.

## API version 2 and legacy workers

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

The loader still accepts v2 adapters and uses their existing project validation
and batch marker. An older worker can announce the original capability fields
or use the minimal Blender/PNG request. The manager replies with the original
assignment shape to those workers. A current worker accepts an assignment
without a protocol field from an older manager. Legacy workers retain their
earlier unknown-version fallback.

## Build an integration with an AI coding assistant

Give the assistant this contract, the Color Bars adapter, and
`tests/test_render_contract.py`. Add official documentation for the render
application and a small project you can share.

> Build a queuetie renderer adapter for [application and version] on
> [operating systems]. Follow Color Bars for the adapter structure. Use the
> application's documented command-line renderer and keep scheduler changes
> out of the implementation. Identify whether frames can render independently
> before enabling batching. Add preflight, a fixture with known output, and a
> test that aborts rendering before publication. List any unverified renderer
> assumptions and avoid production scenes or credentials.

Run the adapter over loopback with a disposable queue before pairing other
computers. Compare its published frame bytes with a known render and test an
interrupted worker. Use [Testing](../docs/TESTING.md) to record the results.

### Blender preview capability

Protocol 2 Blender workers can advertise `preview_renders: true`. Preview
assignments use `mode: "preview"` and `assets.preview` with validated independent
`resolution` and `samples` objects. Each has `type: "relative"` with an integer
`value` from 1–100, or `type: "fixed"` with `width`/`height` for resolution and
`value` for samples. Metadata-only assets do not trigger path remapping. The
manager excludes workers without the capability during scheduling and claim.
The Blender adapter applies overrides in both single and batch commands and
mutes File Output nodes in memory. Other renderer adapters are unchanged.
