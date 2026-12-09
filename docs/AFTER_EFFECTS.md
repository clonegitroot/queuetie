# After Effects pilot

This opt-in pilot uses Adobe's `aerender` executable and the output module
saved in the project. It runs in a separate queuetie queue via Python 3.12 or
later. [Adobe’s aerender guide](https://helpx.adobe.com/after-effects/desktop/render-and-export/automate-rendering/automated-rendering-network-rendering.html)

| Platform | After Effects versions accepted | Native pilot verification |
| --- | --- | --- |
| macOS | 26.5.0 | 26.5 build 89 on Apple silicon |
| Windows | 25.5.0, 26.5.0 | 25.5 build 4 |

Use the same After Effects version on the submitter, manager, and workers for
each queue. Use a project saved in a format that version can open. The
[progress log](PROGRESS.md) records the signed-in desktop checks.

## Prepare a project

1. Save a separate binary `.aep` project, up to 512 MiB. Add the composition to
   the After Effects Render Queue and note its one-based item number.
2. Keep exactly one output module on that item and set its format to **PNG
   Sequence**. Set **Post-Render Action** to **None**. Use the saved render
   settings and the composition's frame rate.
3. Use a self-contained composition with independent frames. Any frame should
   look the same when rendered alone or as part of a continuous render.
   Projects that need linked footage, Dynamic Link, external fonts or plug-ins,
   cache warming or earlier rendered frames are outside the pilot. Review the
   project before submitting it. The CLI asks for this confirmation, validates
   the project snapshot and checks the rendered PNGs.
4. Use the composition's absolute frame numbers as `aerender` sees them. Set
   `--start 0` for a composition starting at zero. An explicit `--end` is
   inclusive. Both preview and full jobs use the saved output settings.

## Start a dedicated queue and submit

Run from the queuetie source or the packaged `Runtime` folder. This macOS
example gives the pilot its own queue directory and renders frames 1 and 3.
Use a fresh destination pattern for each test.

```sh
export QUEUETIE_RENDERER_MODULE=render_modules.after_effects
export QUEUETIE_DATA="$HOME/queuetie-after-effects-pilot"
AE_RENDER="/Applications/Adobe After Effects 2026/aerender"
python3 queuetie.py --renderer-executable "$AE_RENDER" --port 8775
```

### Submit from After Effects

1. Open the saved project in After Effects. Choose **File → Scripts → Run Script File** and select **Queuetie for After Effects.jsx** from the macOS or Windows suite, or `packaging/after-effects/Queuetie.jsx` from source.
2. Choose the render queue item, frame range and step, priority, and frames per task. Use the local pilot queue’s port and optionally choose a delivery folder. Leave task size blank to use the queue default. Confirm the saved PNG output and self-contained project requirements.
3. Click **Save and Add to Queue**. The script saves the open project and sends that copy to the manager on this computer. If After Effects blocks the request, enable **Allow Scripts to Write Files and Access Network** under **Preferences → Scripting & Expressions**.
4. Open **Render settings** on the queuetie job card to edit priority or frames per task. For a running job, the current tasks finish before the new size is used. **Job details → Requeue a frame range** submits a different range as a separate job.

### Submit from the terminal

In a second terminal, run:

```sh
export QUEUETIE_RENDERER_MODULE=render_modules.after_effects
AE_RENDER="/Applications/Adobe After Effects 2026/aerender"
python3 submit.py "/absolute/path/shot.aep" --manager http://127.0.0.1:8775 \
  --aerender "$AE_RENDER" --queue-item 1 --confirm-pilot-project \
  --start 1 --end 3 --step 2 --frames-per-task 2 --priority 1 \
  --output "/absolute/path/output/shot-####.png"
```

On Windows use PowerShell with `$env:QUEUETIE_RENDERER_MODULE` and
`$env:QUEUETIE_DATA`, `py -3.12`, and the path to `aerender.exe` under the Adobe
installation's `Support Files` directory. The dashboard for the example is at
`http://127.0.0.1:8775`.

The same pilot queue can use LAN workers. Enable and pair them using the
dashboard and the existing [worker setup](USER_GUIDE.md). Set the pilot module on
each worker and run `python3 lan.py WORKER_URL --renderer-executable AERENDER`.
Pass the paired key with `QUEUETIE_WORKER_KEY` as with the existing CLI.
For automatically configured HTTPS, use the part of the link before `#` as
the worker URL, the part between `#` and `&sha256=` as the key, and the part
after `&sha256=` as `--host-trust-code`.
Workers need a matching After Effects installation and worker protocol 2.
Use a dedicated render session and only submit projects you trust.

A failed frame leaves the job's already verified frames available. Review the
worker or manager render log for Adobe errors and compare the selected queue
item, frame range and saved output module. To stop using the pilot, drain and
stop its processes and keep its directory and delivered PNGs. Launch Blender
against its own queue with the pilot environment removed.
