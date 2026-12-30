# User guide

## 0.4 changes

Use a new versioned output path for each revision. Existing filenames block delivery. Preserve the earlier files and submit a copy with a new output path. The published 0.4.0 build requires hard links and checks all compositor groups. The pending compatibility fix supports Windows drives reporting unsupported links and checks the active compositor, including nested groups. If an active File Output node is identified, mute it in a separate saved copy only if you do not need those passes. Keep the original project intact.

Accept render verifies delivery. Mark finished closes a job without delivery verification, including Ready to review jobs whose output is unavailable. All Finished jobs are eligible for manual archiving and the configured automatic archive interval. Older jobs with no known completion date start that interval at upgrade. Back up the entire stopped queue and external output folders before upgrading. Disable automatic cleanup before reverting to older software.


queuetie is a local-first render manager for creatives. Run it on a workstation or share render work across your private network. This guide walks through the Blender workflow. For After Effects and other integrations, see the [After Effects pilot](AFTER_EFFECTS.md) and [renderer adapter guide](../render_modules/README.md).

## Install the full suite

Download [queuetie 0.4.5](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.5). For an upgrade, stop the manager and back up your queue first.

Install Blender 4.5 or later. Each suite includes the desktop entry point,
a LAN worker, and the same Blender extension. The packaged launchers use
Blender’s Python runtime.

| Platform | Install | Open queuetie |
| --- | --- | --- |
| macOS | [DMG](https://github.com/clonegitroot/queuetie/releases/download/v0.4.5/queuetie-macos.dmg) | Drag **queuetie.app** into Applications |
| Windows | [Setup EXE](https://github.com/clonegitroot/queuetie/releases/download/v0.4.5/queuetie-windows-setup.exe) | Choose **queuetie** from Start |
| Linux | [Debian/Ubuntu package](https://github.com/clonegitroot/queuetie/releases/download/v0.4.5/queuetie-linux.deb) or [portable archive](https://github.com/clonegitroot/queuetie/releases/download/v0.4.5/queuetie-linux.tar.gz) | Choose **queuetie** from the app menu or run **./Start-Manager.sh** from the archive |

In Blender, choose **Preferences → Get Extensions → Install from Disk** and select **Install in Blender.zip** from your suite. Enable Blender’s **Allow Online Access**. A [standalone copy of the extension](https://github.com/clonegitroot/queuetie/releases/download/v0.4.5/queuetie-0.4.5.zip) is also available.

The Mac app is ad hoc signed. The Windows installer is unsigned. If Blender is installed in a custom location, select its executable in the desktop app. The portable launchers also accept `QUEUETIE_BLENDER`.

The manager stores its queue in `~/Library/Application Support/queuetie/Queue` on macOS, `%LOCALAPPDATA%/queuetie/Queue` on Windows, and `${XDG_DATA_HOME:-~/.local/share}/queuetie/Queue` on Linux. To keep an existing queue, stop the old manager first. On Mac, use **Setup and diagnostics → Choose Queue Folder** in the stopped app. In the portable launchers, set `QUEUETIE_DATA` to the existing folder before starting.

## Native installers

Build the installers using the [release guide](RELEASING.md). The Mac DMG installs through the Applications folder. Windows setup adds queuetie to the Start menu and an uninstall entry to Windows Settings. The Debian package installs a queuetie desktop entry on Debian-based distributions. Other Linux distributions can use the portable tarball. The native installers keep queues and pairing settings in the existing per-user data folders.

## Dashboard layout

Use **Queue**, **Workers**, and **Settings** to switch between daily work and configuration. The queue shows how many jobs are rendering, waiting, and ready to review. Filter or search jobs and choose **List** or **Board**. The browser remembers the layout, job filter, and preview preference. Use **Sort by** for job order, name, submission order, and finish date. List can also group Done jobs first or last. Manual rearrangement is available in **Queue order**. Board columns scroll independently inside the window. Narrow windows can scroll across the Board or use **Status column** to jump to a stage. Filters keep the column headings visible. Use **Show more** to load older entries. In **Settings → This browser → Appearance**, choose System, Light, or Dark. Done jobs open on demand. Use **View job** or **View frames** to open a job dialog. Queued jobs have a **Priority** popover with High, Normal, and Low choices. Open **Render settings** to change priority, task size, or the assigned worker. **Job details** contains the log, output location, frame-range requeue and activity.

Click **Open output folder** on a rendered job to reveal its destination on the manager’s desktop. For a headless or studio manager, use **Copy folder path** in Job details. Completed test jobs and jobs without a configured destination use the job’s queue folder.

On macOS, **Open Workers** in the launcher goes directly to pairing and controls for this computer. The Workers page uses the computer name by default and adds a suffix when names collide. To set a persistent display name, open a worker’s settings and choose **Rename**. Settings groups shared folders and advanced rendering, team access, appearance, and updates.

## Render a shot

A fresh local Blender queue opens the setup wizard. Choose **One machine** to work and render on the same computer, **My own machines** to add helpers, or **Studio with a server** if a dedicated computer hosts the shared queue. You can reopen it from **Settings → Setup wizard**.

Download **Install in Blender.zip** from the wizard. In Blender, open **Preferences → Get Extensions**, choose **Install from Disk** from the top-right menu, and enable **Allow Online Access**. Choose the render destination in Blender's **Output Properties**. Use **Shared asset folders** in the multi-machine walkthrough to map linked project folders across operating systems. Set the queue storage folder separately from the launcher with the manager stopped.

For one computer, choose **One machine** to connect Blender and send a test render. Review the test in Queue, then choose **Queue full render**.

For multiple computers, prepare secure pairing on the manager and restart it once active work finishes. Copy one link per computer. On the other machine, open the full app and go to **Workers → This computer → Add a render queue**, paste the link, and select **Lend this computer only**. The wizard shows when the computer is available and lets you give it a display name. For a studio, the wizard first asks which device will host the queue. Choose Mac or Windows, Linux (including a headless homelab), Windows with WSL 2, or QNAP running QTS. The QNAP route covers shared folders and the prerequisites for running the manager in Container Station. Once your studio manager is running, the wizard can create team invites from its local dashboard. Use an authenticated HTTPS gateway for centrally managed access. See the [studio guide](../deploy/studio/README.md). Open **Get AI help with this setup** to preview and copy a prompt for the selected host. The prompt asks the AI to confirm your hardware and software versions, then guide you one step at a time without asking for pairing secrets.

Start with a simple saved scene so you can verify the workflow before submitting a production shot.

1. Save a scene in Blender and select **Output Properties → queuetie → Test Frames**. Choose queue priority and the number of frames each task should render, or use the queue default. Click **Add to Queue**. **Full Render** opens the same settings for the whole shot. Blender supplies the frame range, frame step and output settings.
2. Open the [dashboard](http://127.0.0.1:8765) to inspect the first, middle, and last distinct frames at half the configured render scale.
3. Click **Queue full render** on the test job, confirm the frame range, and submit to render from the same scene snapshot. Production jobs support PNG and single-layer OpenEXR, respect Blender’s frame range and step, and write to the saved output path. Test images stay in the dashboard.

**Pause** halts unfinished work and preserves published frames. **Resume** and **Retry remaining frames** pick up from those frames. **Mark finished** closes the job without checking delivery, and **Abort** ends the job. Queued jobs of equal priority start in submission order by default. In the **Queued** board column or **List**, drag the handle above or below a queued job of the same priority. You can also focus the handle and press **↑** or **↓**. Moving a job preserves its priority and affects what starts next.

Full renders longer than ten requested frames start with four production frames distributed across the range. Open **Job details** to see the estimate once those frames have rendered. queuetie updates it as the job continues and available renderers change.

When requeueing a full render, **Keep existing frames** reuses verified frames belonging to the source job. Choose **Overwrite existing frames** to rerender and replace files in the selected range. A job that encounters an existing output without permission to replace it moves to **Needs attention** and sends a render notification that opens the job.

Under **Settings → This browser → Custom buttons**, choose one action beside the card chevron and up to four along the bottom. The header action is available when the card is collapsed. The bottom actions and the fixed **Job details** button appear when the card is expanded. Assign **Pause / Resume** to either position; it also remains available in **Job details**. Selections are saved for this browser and queue connection.

Use **Settings → Rendering & files → Frames per task** to set the default for new jobs. Choose **Render settings** on a job to override its default.

Choose **Smart → Super Smart** to let queuetie sample an animation and give heavier sections to faster workers. Sampled frames are part of the final render. In Blender, clear **Use queue default for task size**, then enable **Smart task size** to set **Super Smart** for that submission. Changing the queue default applies to future jobs. Changing a running job uses its existing timings and leaves current frames with their workers until a safe handoff.

When expensive and light frames alternate, queuetie compares workers on the same part of the pattern. It also measures how long frames take to reach the queue after rendering. The finish estimate follows the worker with the longest predicted remaining assignment when there is enough evidence. Scene changes and network delays can still move that estimate.

Open **Job details → Tasks** to inspect **Frame complexity**. Solid cells show measured frames, striped cells show estimates, and faint cells mark gaps in the evidence. Hover or tap the strip, or focus the frame slider and press the arrow keys. Zoom in to inspect a busy range. The detail shows the worker and available predicted and actual render times.

Super Smart starts off on upgraded queues. Turn it off to return to regular Smart. Keep a stopped-queue backup before upgrading if you may need to restore the queue with an older manager.

- **Smart** allocates every remaining frame. One machine gets the whole range. Multiple machines split it by recent render speed, with equal shares until timing is available. Smart waits for a consistent speed difference across busy workers before splitting work again. It estimates the time each machine needs to restart, including the cost of a slow first frame. A late worker joins when its estimated contribution justifies the interruption. Smart uses cautious estimates for unfamiliar workers. Machines publish their current frames before changing assignments. A worker that finishes its range can help an active Smart job before starting a queued job of equal or lower priority. It moves on if the active job has one frame left or the expected gain is too small to justify reloading the scene. Deferred delivery assignments keep their existing behavior.
- **Unlimited** gives one machine all remaining frames when it renders alone. With several machines, each gets an even share in one task.
- **Fixed** sets a maximum. For example, 43 frames at 20 per task normally produce groups of 20, 20 and 3. With three available machines a new 43-frame job instead gets balanced groups of 14, 14 and 15. When there are more eligible machines than groups, the manager splits the remaining frames into smaller groups. Use 1 for individual frames.

When you change the size or the manager accepts a new worker into the job, machines finish their current frames before the manager redistributes unfinished work. This can reload the scene. Published frames stay in place. A single frame cannot be split. A specific machine or pool assignment still limits who can help.

Once all groups are in flight and each busy machine is identified, free machines can start the next eligible job in priority and queue order. Jobs that share an output folder run in sequence. To pause the entire queue for an update, drain the manager and wait for all active jobs to finish.

Choose **Requeue a frame range** in **Job details** to change which frames a job renders.

Use **All jobs** for the Kanban board. Completed renders enter **Review** until you choose **Accept render**. Under **Render on**, select Auto, Manager only, or a specific helper. Reassigning a running job lets in-flight frames finish by default. Choose **Reassign now** to interrupt them. Set a pool or drain a worker from the Workers panel. Updating a packaged helper gives it an identity that persists across launcher restarts.

When a job has a configured destination, queuetie publishes one full-resolution file at that destination. The dashboard produces previews on demand from the canonical PNG or OpenEXR. The cache is capped at 32 MiB and 192 images. Preview eviction preserves rendered originals. Earlier versions’ existing files are retained. Jobs without a destination keep frames in the queue folder. Existing jobs and their output files are preserved as they are.

For a headless studio, use **Settings → Queue host** to control local
rendering. A new server starts as a dedicated queue manager. Disabling
participation lets an already admitted local frame or batch finish. Remote
workers can keep rendering and delivering files, and new work waits when
no eligible worker is available. If you connect through **Work in a team
queue**, Blender continues submitting to your local queuetie address and
the workstation forwards submissions to the studio. The
[QNAP installation guide](../deploy/qnap/README.md) covers image import,
certificate verification, and mounting existing project shares.

### Draft animation previews

Choose **Output Properties → queuetie → Queue Preview** in Blender, or **Job
details → Job actions → Queue preview** in the dashboard. Preview renders use
the selected frame range and step. Cycles and Eevee are supported.

Start with Half, Quarter or Quick draft, then adjust resolution and samples.
Each control independently supports a percentage of the scene or a fixed value.
For example, 25% resolution turns 1920 × 1080 into 480 × 270; 25% samples turns
128 samples into 32. The scene's saved resolution percentage is included.
Cycles uses the chosen maximum samples with its existing adaptive sampling and
denoising. Fixed resolution accepts width and height.

Save a named preset to share it across the queue. In Blender enable **Save preset
across this queue**. In the dashboard open **Manage shared presets**; saving an
existing name updates it, while a new name creates a preset. Existing jobs keep
the settings they were submitted with.

Drafts go beside the configured output folder: `shot01/` becomes `shot01_prev/`,
then `shot01_prev_02/`. Filename prefixes stay the same inside each separate
folder. Previews mute compositor File Output nodes in memory, so they produce
the main output without writing separate passes into production locations.
The saved scene stays unchanged.

After completion, **Queue full render** creates a separate job with the original
quality settings and production output path. Update the manager, Blender add-on
and participating workers to use previews. Older workers can still render
ordinary jobs.


## Pair workers

Click **Pair worker** in the manager dashboard, paste its link into the worker launcher on any supported OS, and keep the worker window open. On the next launch, press Enter to reconnect. Use the same Blender version across machines. The dashboard lists each helper’s version, device request, and current frame.

Helpers online when a job starts can claim its frames. The manager supports up to 16 concurrent helpers per job and takes over assignments that expire. The worker endpoint uses authenticated HTTP for a trusted private network. Keep the pairing link private. Compatibility with earlier workers is retained for PNG jobs.

On a farm with [strict pairing enabled](../deploy/studio/README.md), create a separate link for each worker. Open the link in the worker launcher within 10 minutes. After pairing, that worker can reconnect with its saved link and identity. If an administrator revokes the pairing, create a new link and paste it into the same launcher.

### Turn on secure pairing and LAN discovery

1. On the computer hosting the queue, open **Settings → Network & pairing → Secure worker connections** and click **Set up secure pairing**. queuetie prepares the host identity and enables discovery and individual worker links. Your operating system may ask to allow incoming connections.
2. After active jobs finish, restart queuetie. Allow access on your private network. Existing shared-key workers need fresh pairings.
3. On the second computer open **Workers → Lend this computer**. Select the host by computer name and address. On the host open **Workers → Nearby workers**. Compare all ten characters on both computers. If they match, choose **Approve pairing**. Enter the eight digits on the lending computer and choose **Start lending** within three minutes. Return to your local queue using **Queue connection**. Lending keeps your dashboard and submissions local.
4. If discovery is blocked, the computers use different subnets or the host uses custom HTTPS, choose **Pair worker** and use **Add a render queue by link** on the other computer.
5. For standalone nearby pairing, type `?` in the standalone worker launcher and choose the manager. Ask the host for the code from **Workers → Nearby workers → Copy host trust code** and paste it at the prompt. Read the six-character request label to the host. The host matches that request and sets a one-time passcode, which you enter within three minutes.

You can turn off nearby pairing and keep secure links. Windows uses built-in Windows PowerShell and .NET. No OpenSSL install or manual certificate import is needed. Other hosts use OpenSSL. A studio with its own HTTPS can use **Advanced network settings** to choose a hostname and existing HTTPS files. Its workers use their system’s existing trust configuration. Settings supplied at launch show as locked. Keep links and the host trust code within your team.

### Reconnect after changing networks

Updated computers with a saved automatic HTTPS pairing find their original queue
again when its address changes on a reachable private IPv4 LAN. Keep both host
and worker updated and allow queuetie's private network access. The existing
pairing and team membership stay in place, including a team connection saved
before the move. Recovery for already-paired computers stays available when new
nearby pairing is off.

While searching, **Workers → This computer** shows Reconnecting and offers
**Retry connection**. **Queue connection details** shows the saved address and
the recovery reason. No new invitation is needed for an ordinary IP change.
An administrator's revocation, a replaced host certificate, unpinned legacy HTTP
pairing, or an unreachable network needs the indicated setup or network action.
Custom HTTPS hosts retain their DNS/hostname configuration.

This does not move browser-only bookmarks or their cookies from an old remote
IP. Open the dashboard through the joined local queuetie app. For managed
deployments, `QUEUETIE_RECOVERY=0` disables automatic relocation and recovery
advertising while preserving saved pairings and direct secure connections.

## Terminal and server mode

```sh
python3 queuetie.py --blender /Applications/Blender.app/Contents/MacOS/Blender
```

On Windows or Linux, supply the platform’s Blender executable. The dashboard and submit API listen on loopback. On a headless server you can forward port 8765 over SSH to manage the queue from your workstation. Production output paths must be writable and valid on the manager machine. Workers connect to the private LAN listener and receive scene snapshots.

Use `--worker-bind <LAN IP>` to choose a network interface. Advanced workers can run `python3 lan.py <worker endpoint> --blender <path>` with `QUEUETIE_WORKER_KEY` set in the environment. `--cycles-device` accepts `AUTO`, `METAL`, `OPTIX`, `CUDA`, `HIP`, `ONEAPI`. Legacy `CPU` and `SCENE` launcher values use the automatic per-scene policy. The manager and workers default to Auto. Windows and Linux try OptiX, CUDA, HIP, then oneAPI. macOS tries Metal. Cycles uses CPU only for a saved explicit CPU choice or a temporary manual CPU override. GPU Compute and untouched scenes require GPU sampling. Each updated worker keeps its saved Blender preferences unchanged. The Workers tab shows the available backend in Auto mode. Set `QUEUETIE_CYCLES_DEVICE` to choose another backend in a portable launcher.

### When a Cycles device is unavailable

Update your Blender workers before updating the manager. Older helpers remain paired but cannot claim Blender jobs until updated.

Open **Job details → Tasks** to compare the requested device with the latest selection. **Verified** means Cycles reported the path-tracing device. **Selected** means the device was configured but the trace was unavailable. The Workers tab and notification bell identify problems. Other eligible machines can keep rendering.

When the last matching device fails, the job waits. Checks retry after 30 seconds. Choose **Retry device check** to check sooner, or **Continue on CPU** or **Continue on GPU** for a temporary switch. This applies only to the waiting job. Once the original device type becomes available again, in-progress frames finish and new frames return to it. A later outage needs a new override.

This release supports one active Blender scene per submission. External assets can be packed or referenced through shared-folder mappings. Other render engines’ applications and an iPhone companion are outside this release.

### Windows desktop window

Open **queuetie** from Start. If Blender is unavailable, choose your
`blender.exe`. Select **Start queuetie**, then **Open dashboard** to manage
the queue. The desktop window also opens the Blender extension, queue folder,
and manager log. Closing a window that started queuetie stops that process.

### Compact jobs and task progress

Use the arrow beside a job title to collapse its card to the title and status.
Open **Job details → Task progress** to see waiting frame ranges, assigned
frames, completed counts per machine, and average frame times as they arrive.

Choose **Delete job** under **Job details** to remove a job from the queue.
Pause or abort a rendering job and let current work stop first. Deleting a
job permanently removes its uploaded scene, internal copies, logs, and queue
history. Files delivered to an external output folder stay in place.

## Shared Blender assets

In the dashboard, open **Settings → Rendering & files → Shared asset folders → Add shared folder**. Each mapping describes the same physical folder as seen by Blender on each platform. Mount the share before starting the manager or worker. Use **Browse folders** to choose the folder on this computer and **Check this folder** to check read and write access independently. Enter the equivalent path for each other operating system. Checks on this computer cover its own mount. Workers check their mapped paths when they render.

```json
[
  {
    "macos": "/Volumes/Studio",
    "windows": "\\\\fileserver\\Studio",
    "linux": "/mnt/studio"
  }
]
```

A Windows drive mapping such as `"S:\\"` also works if the worker can see that drive. UNC paths avoid relying on a particular user session’s drive letters. Add a separate mapping for each shared root, then submit from the updated Blender extension. Both absolute references and Blender-relative paths such as `//textures/logo.png` are resolved against the original project and translated for the renderer. Jobs retain the mappings captured at submission. If Blender submits from a different OS than the manager, put the output destination under a mapped root too. The manager publishes to its own path for that root.

Scenes with external assets queue directly. During rendering, each worker resolves the linked files using the job’s saved mappings. If a link is inaccessible, the render log identifies the affected path. Update the shared-folder mapping and submit again, or pack the files into the scene.

In Blender, choose **Output Properties → queuetie → Check linked assets** to see missing local files and missing files under the manager’s configured shared folders. Choose **Find in Scene** beside an asset to select objects that use it and reveal the active object in an open Outliner. Switch to Object Mode and a view layer containing the objects if they cannot be selected. Results distinguish paths outside the mappings and assets the manager could not check, including filename patterns for tiles and sequences. Workers still check their own mounts when they render.

This covers external Blender data paths for images, linked libraries, movie clips, sounds, fonts, cache files, and volumes exposed through Blender. Test renderer-specific caches and third-party add-on dependencies with Test Frames before queuing the full sequence.

### Asset snapshots in the M6 preview

In **Blender → Output Properties → queuetie → External assets**, choose the mode before submitting either a test or a full render.

| Mode | What to use it for |
| --- | --- |
| **Shared paths** | The existing workflow. Workers use the saved mappings and resolve the files when the job renders. |
| **Managed snapshot** | The submitter can read the scene and dependencies, and the workers may have no access to the studio share. queuetie uploads the files and verifies and reuses their exact contents. |
| **Verified shared** | The manager and every eligible worker can read the mapped folders. queuetie records the dependencies’ checksums and copies them into render scratch only after verifying the bytes. A changed, missing, or unreadable file stops the render with a log entry. |

With **Shared paths** selected, enable **Ignore missing linked assets** in the **Test Frames** or **Full Render** dialog to render using available files. The option is off by default. Missing textures, objects, or other linked content can change the image, so review the test frames before promoting the job. Promotion and requeue keep the job’s setting. Update the Blender extension, manager and any workers you want to use for these jobs. CLI submissions can use `submit.py --ignore-missing-assets`.

Snapshot jobs require the preview extension, manager, and workers. A snapshot can include up to 256 dependencies. Administrators can set separate size limits for Shared paths scenes and snapshot archives in **Settings → Rendering & files → Queue storage**. Both default to unlimited (0). The manager keeps 10 GB free by default and allows space for simultaneous transfers and snapshot extraction. Update the manager, submitting workstation, Blender extension and snapshot workers for large files. Blender checks the receiving queue before uploading. The manager sends rejection notices to the submitting member and administrators. If the connection drops, check the queue before retrying. Use packed assets for dependencies without a single supported file, such as image sequences, UDIMs and external Blender libraries, or use **Shared paths**. Test third-party and simulation dependencies separately. The preview tracks Blender file paths for local images, movie clips, sound, fonts, caches, and volumes exposed by Blender.

Choose **Queue full render** to keep a test job’s inputs and saved mappings. To pick up changes to either, submit from Blender again. Snapshot modes handle render inputs. The manager still needs a writable output folder when you request delivery outside the queue.

Try the preview on a disposable queue or a separate stopped copy of an existing queue. Back up the entire stopped folder with a tool that preserves hardlinks, and back up external outputs separately. Keep the matching manager for any pending snapshot jobs. Restore the pre-preview copy if you go back to an older manager.

## Storage and performance

Open **Settings → Rendering & files → Queue storage** to set a retention window and estimate how much space can be cleaned. Cleanup covers inactive jobs’ temporary render directories. It preserves scene snapshots, logs, previews, and published output. Existing files from older releases are kept.

Open **Workers → Render performance** to see completed-frame timings by worker, version, and backend. A job with enough samples shows a suggested batch size. A promoted job can reuse samples from its exact test snapshot. Use the suggestion or keep a manual value.

## Monitor a busy queue

Choose **Needs attention** to find paused and failed jobs and queued jobs
with a reported blocker. The board groups those jobs in the same column.
Use the priority selector on an active job to move it ahead of lower-priority
work. **Remote workers ready** counts available remote computers. The queue
host's rendering state appears under **Workers**.

## Wake, restart, and power settings

Open **Workers** and select **Set up wake** on an offline computer. Save
its wired Ethernet MAC address. **Wake up** appears on its row. To edit
the saved address, open **Details and controls → Change wake address**. The manager sends a Wake-on-LAN
broadcast from its local network. The worker must support Wake-on-LAN and
be configured to wake from the intended sleep state. A routed VPN normally
does not forward that local broadcast.

Individually paired HTTPS workers can be asked to **Restart worker**. The
worker finishes its current task and starts a fresh worker session. The
machine stays signed in. **Keep awake while rendering** uses the macOS or
Windows sleep assertion during rendering. It applies to the next task and
releases when the rendering process exits. The manager dashboard's
**Restart queue host** finishes its active job before restarting the manager.

Open **Workers → Connection diagnostics** to copy a report about host
reachability, the renderer and worker state without sharing pairing links,
network addresses or computer names.

## Deferred delivery over a VPN

On the computer that will render for another queue, open **Settings →
This computer → Deferred delivery (VPN)**. Enable deferred delivery,
choose an existing writable local render folder, and save. Turning the
setting off keeps the selected folder for later. A portable or
command-line worker can use `QUEUETIE_WORKER_SPOOL` with an absolute
local folder. Use an individual HTTPS pairing link from the manager.

With deferred delivery enabled, choose **Pause uploads** to keep collecting frames locally during the
current assignment. An upload already underway can finish. When the
assignment is finished and uploads are paused, the worker waits before
taking more work. Choose **Resume uploads** to send the locally staged
frames while the assignment is still valid. Resume uploads before turning deferred delivery off. The local render folder
holds a copy. Final delivery uses the job's saved output destination.

In Blender, choose **Managed snapshot** under **External assets** and submit
a **Full Render**. Queuetie packages and verifies the supported dependencies.
The deferred worker accepts managed snapshots because it needs the packed
inputs before it can continue without the share or the VPN connection.

The worker saves completed frames and a `render.json` manifest in a unique
subfolder and then uploads the task's frames. The manager allows up to
30 minutes without contact once the packed inputs are ready. When the VPN
comes back during that window, the running worker retries upload. Staged
frames stay in the local folder, including after a worker or manager restarts.
If the original assignment expires or is cancelled, use the local copies for
manual transfer after checking the project and frame range. The manager
rejects stale automatic uploads. Already uploaded copies stay in the folder
until the operator removes them.

## Install manager updates from the dashboard

Starting with the 0.3 desktop launcher, open the manager's own dashboard
and go to **Settings → App updates → Check for updates → Install**.
A compatible stable runtime update lets the current job finish first.
The launcher restarts the manager and restores the previous runtime if the
candidate fails to start. Queue data stays in the selected queue folder.

A one-time manual installation of the 0.3 launcher enables this feature
on older desktop installations. The dashboard updates the manager runtime.
If Windows shows **The manager update folder is unavailable**, let the
current render finish, quit queuetie from the notification area, and back
up the stopped queue. Download **Windows Setup** from the update dialog
or [GitHub Releases](https://github.com/clonegitroot/queuetie/releases),
install it over the existing installation, and reopen the same queue.
After the first update from an older dashboard, reload the page and open
**Settings → Check for updates** again. Under **On this computer**, compare
the manager, launcher and locally detected Blender add-ons. Check each
workstation from its own dashboard.

- If the launcher is older, choose **Update launcher** after updating the
  manager. On macOS, quit and reopen queuetie once the update finishes.
  On standard Windows installations, quit from the tray within an hour.
  Setup waits for exit, installs the verified package and reopens queuetie.
- For an older Blender add-on, choose **Download Blender add-on**. In the
  affected Blender version, open **Preferences → Add-ons → menu → Install
  from Disk**, choose the ZIP and confirm. Use **Check again** in the
  dashboard. The scan reads installed manifests in standard local profiles.
  A custom profile or another computer can show an unknown version.
  Updated add-ons also offer **Check add-on** in Output Properties.
- Standalone worker-only packages and Linux packages use their platform
  installers. The studio supervisor and gateway ship in the container image.

## Keep the desktop manager running

Close the launcher window to leave the queue running in the macOS menu bar or
the Windows taskbar notification area. Use the queuetie icon to reopen the
launcher, open the dashboard, or quit. **Quit Queuetie** stops a manager started
by this launcher. A manager started separately stays under its own launcher.

**Start at login** is optional. On macOS, look under **Setup and diagnostics**.
On Windows, right-click the notification icon. Sign-in startup leaves the
browser closed until you choose **Open Dashboard**. If macOS requests
approval, use **Open Login Items Settings** to complete setup.

## Studio recovery and render adapters

The [studio deployment](../deploy/studio/README.md) describes optional Kubernetes-based manager recovery and its storage requirements. It requires a working Kubernetes cluster and single-writer storage.

The bundled renderers are **Blender** and **Color Bars**, a small Python renderer that makes animated PNG sequences. A queue uses one renderer. Set `QUEUETIE_RENDERER_MODULE` consistently for the manager, workers, and command-line submitter to use another renderer. Use a separate queue directory when switching renderers.

To try Color Bars without Blender, run these commands from the source checkout or packaged runtime directory:

```sh
export QUEUETIE_RENDERER_MODULE=render_modules.colorbars
export QUEUETIE_DATA="$PWD/colorbars-queue"
python3 queuetie.py
```

In a second terminal:

```sh
export QUEUETIE_RENDERER_MODULE=render_modules.colorbars
printf '{"width":320,"height":180}\n' > sample.json
python3 submit.py sample.json --start 1 --end 8 --output "$PWD/renders/bar-####.png"
```

Use the dashboard’s pairing link to add LAN workers running the same module. For an explicit renderer executable, pass `--renderer-executable` to the manager or `lan.py`. Existing `--blender` commands still work. See the [renderer adapter contract](../render_modules/README.md).

## Online updates

Choose **Settings → Check for updates** in the shared dashboard. queuetie checks the latest stable GitHub release, displays the release notes, and links to the available platform packages. The [studio container](../deploy/qnap/README.md#updates) can install compatible manager updates directly after its active render finishes. It uses an existing GitHub CLI login when available. Operators can set `QUEUETIE_UPDATE_TOKEN` to a read-only GitHub token with access to the private repository. Without API access, open **GitHub Releases** in a browser signed into GitHub.

In the update dialog, administrators can choose **Drain queue for update**. Let the active job finish and wait for **Queue drained**. Newly submitted jobs stay queued. Stop the manager, make the stopped-queue backup, then replace the app. A manager restart resumes scheduling. Select **Resume queue** to cancel a drain without restarting.

Stop any active manager or worker before replacing its app or launcher files. Queue and worker pairing settings are stored outside the portable packages. Install the extension ZIP from the new package in Blender when the extension changes.

Before upgrading an existing queue, let active jobs finish and back up the stopped queue folder and any renders delivered to external folders. Keep the original backup for rollback and test the upgrade on a separate copy. External output references retain their saved paths when you move the queue directory. To roll back a schema upgrade, open a fresh copy of the pre-upgrade backup with the older manager. See the [backup and restore rehearsal](TESTING.md#rehearse-a-stopped-queue-restore) for the procedure and verified source versions.

### Copy or restore a stopped queue

In the macOS launcher, stop queuetie and open **Setup and diagnostics**.
Choose **Back Up Queue** and give the copy a new folder name. To restore,
choose **Restore Queue to New Folder**, select the backup, and name the
new copy. The launcher selects the restored copy after validation. Start
queuetie to open it. Keep the backup private and copy external delivery
folders separately.


Run the command below from the source or packaged runtime directory after stopping the manager. Set `QUEUETIE_DATA` to the queue you want to copy and choose a new destination folder under an existing parent directory.

On Windows, stop the queue and open **Queue Backup** in the launcher.
Choose to back up the current queue or restore from an existing backup,
then name a new folder. The launcher selects a successful restore for the
next start.

On Linux, stop the queue and open **queuetie Queue Backup** from the app
menu, or open **Queue-Backup.sh** in the portable suite. The tool uses
Zenity, which the Debian package recommends. Choose a new folder for the
copy. A successful restore is used the next time queuetie starts. When
`QUEUETIE_DATA` is set, the restored files are saved and that explicit
queue selection still applies.

The same copy service is available for headless installations and automation:

```sh
QUEUETIE_DATA="/path/to/stopped/queue" python3 queuetie.py --copy-queue-to "/path/to/new/backup"
```

The copy preserves internal hardlinks and checks SQLite integrity before making the destination available. To restore, run the same command with the backup as the source and a fresh destination, then start the matching manager using that destination. Keep the backup private because it contains pairing state. Back up files delivered outside the queue separately. Their saved paths do not change during restore.

## Build and verify

Run `packaging/build-release.sh` on macOS with Xcode and Python 3.11+ to rebuild all platform archives and the Blender extension. Run `python3 tests/test_farm.py -v` on macOS or Linux to check queue controls, distributed assignment, and worker disconnect recovery.


## Use queuetie on a team

Open **queuetie** on each artist’s computer. On the workstation hosting the queue,
open **Settings → Share with your team**, select the teammate’s access, and
leave **Allow workstation rendering** selected. Send them the one-use invite.
On their workstation, open **Workers → This computer → Add a render queue**.
Choose **Work in a team queue**, paste the team invite, give the queue a name,
and select **Save and connect**. Their dashboard and local submission endpoint
now use the team’s queue, and the computer helps render for it. They can reuse
their existing Blender extension preferences.

Choose **View and prioritize jobs** for a producer who needs to monitor the
queue and move urgent work up. Producers change priority from **Job details →
Queue priority**. The new priority applies when the manager selects its next job.

Use **Lend this computer only** with a worker pairing link to contribute render
capacity while the dashboard and submissions stay on this computer’s local queue. Local jobs wait for an available renderer while this workstation is lending its capacity.

Saved connections appear under **Queue connection** in the dashboard header.
Choose a destination to switch. A workstation helping another queue finishes its
current task before disconnecting. If this computer is running its own local job,
let that job finish before connecting elsewhere. Select **This computer** to return
to local rendering. Switching keeps saved links and redeemed team access, so you
only need a fresh invite or pairing link if the host revokes or replaces access.
Go to **Workers → This computer → Manage saved queues** to forget an inactive
queue on this workstation.

From **Workers → This computer**, use **Pause workstation rendering**
to finish the current task and stop taking new work while helping another queue.
The host labels the worker **Paused by workstation**. **Resume workstation
rendering** makes it eligible again if the administrator also allows jobs.
On the manager itself, **Pause local rendering** lets its current work finish
while compatible remote workers remain eligible.

An invite works once and expires in 10 minutes. After joining, dashboard
access survives manager restarts and stays valid until the host revokes it.
Browser sign-ins renew their saved cookie when they open the dashboard. The
host can disconnect one teammate or everyone under **Settings → Share with
your team**. Worker pairing is managed separately under Workers.

The host must be online to serve the queue. Use a reserved LAN address, or
set `QUEUETIE_TEAM_HOST` to a trusted LAN hostname before creating invites so
the saved endpoint survives address changes. Use this team mode on a trusted
LAN. For remote access and centralized identity, use the HTTPS studio gateway.

## Keep your queue folder manageable

Open **Settings → Queue storage** to inspect space, preview cleanup, and manage
archiving. Set a category's interval to **0** to turn its schedule off.
Archiving releases saved projects and managed snapshot inputs while keeping
job history, queue frames and external outputs. All Finished jobs can be archived
even when delivery is unverified, missing or stored only in the queue. Automatic
archiving follows the configured interval; 0 keeps it disabled.

On the queue host dashboard, open **Backups** while the queue is idle. Enter
the full path to a new folder outside the active queue and select **Create
backup**. Store the copy privately because it includes queue access settings.
Back up externally delivered files separately.

To automate this, enable **Schedule idle backups** and choose an existing
destination folder outside the queue. The defaults are every seven days and
three retained scheduled backups. A due backup waits for the queue to finish
rendering and delivering frames. Settings shows the next due time, last
success, and any delay or failure. Rotation keeps manual backups and skips
scheduled copies it cannot verify. A restored queue starts with its schedule off.

Choose **Verify for restore** beside a backup, then restore it to a new queue
folder. If the original queue is unavailable, enter the managed backup folder
under **Check backup folder**. The stopped-copy command also accepts the
managed backup as its source. Stop the original manager before switching to
the restored folder, then review restored access and delivery paths before
resuming work.

On macOS or Windows, stop the manager and use **Choose Queue Folder** in the
launcher. Choose an empty folder for a new queue or select a complete queue
copy to continue existing work. Selecting a folder leaves the old queue in
place. Use the [stopped queue copy procedure](#copy-or-restore-a-stopped-queue)
to preserve existing jobs. On Linux and in server mode, set `QUEUETIE_DATA`
to the absolute folder path before launching the manager.

### 0.4 · recovery and review

When a workstation stops lending local capacity, its admitted task may still finish. Other workers continue their own tasks after a peer disconnects. Missing work can wait for those tasks to finish before retrying. Changing a pool before a Smart claim takes effect at claim time.

A requested size can differ from the active size while current frames finish. The queue shows both during that interval. If the manager is waiting to save a job's final status, keep it running and check storage availability. It retries the status change without rendering the job again.

If acceptance reports a missing frame, check the manager's storage and restore its original path. Acceptance checks availability. It cannot certify pixel equivalence. When moving a queue use the stopped-copy command so internal frame references follow the copy. Back up external outputs separately. Raw and ZIP/ZIPS scanline EXR validation supports up to 2 GiB decoded per image.

### Checking a waiting job

Look at the queue row for the latest scheduling reason or the names of assigned machines. Open Workers to see which job a busy worker has claimed. A capacity message can appear before the next scheduling scan checks individual workers. Unsaved task size edits survive automatic row refreshes in this tab. Choose Save before reloading or closing the page.

### Retrying jobs with Blender passes

For a job blocked by the Blender File Output check, try **Retry remaining frames** first to check the active compositor. If you need the extra passes, verify each worker can access the correct paths, separate them from main frames and back up existing passes. As queue administrator, choose **Retry with File Output nodes** and confirm. Blender writes those files directly for this job and subsequent retries. They can be overwritten and queuetie cannot recover them.

## Notification center and compact controls

The bell collects queue events with personal read and clear state. Enable optional system alerts in Settings → This browser to receive selected events while the dashboard is open in the background. Mobile Queue controls opens filters, search and sort in a sheet. Job details uses Tasks, Output and Job actions tabs with Pause or Resume in the summary. Copy path uses configured platform mappings.

On queues with many finished jobs, delivery badges can populate after the job list loads. Archive and cleanup still run their full verification when requested.


### Unexpected update package layout

The 0.6.6 hotfix corrects a mismatch between native installs and online runtime
archives. If an older updater reports **This update package has an unexpected
layout**, leave the existing queue intact and install the current platform
package once after stopping and backing up the queue. Native 0.6.5 installs can
accept the corrected canonical package without that layout mismatch.

A different queue schema remains a separate manual-upgrade boundary. The 0.6.5
schema-4 release cannot be installed by a schema-3 updater requiring an identical
manifest schema. The updater continues to reject unsupported schema changes and
failed integrity checks. After a successful manual upgrade, reopen the same queue
and confirm the running manager version in Settings.


### Dashboard database contention (0.6.7)

If 0.6.6 starts but the dashboard loses its manager connection and the log reports
`database is locked` in `notifications.observe_workers`, update the queue host
to 0.6.7. Worker-list requests are now read-only; notification sampling runs
only in the manager background loop and retries on a later pass when storage
is busy. Keep the existing queue folder and database companion files intact.
This patch does not change the queue schema or require pairing again.


### Reopening a running Windows manager

Closing the queuetie window keeps it in the notification area. Starting it again
reopens the existing window rather than starting a second manager. A temporarily
busy manager remains available through **Open dashboard**. If another manager
is still starting, queuetie waits briefly; if it stays unresponsive, quit it from
its existing tray/menu-bar icon and try again. Keep the queue folder intact.
Use Windows Setup 0.6.7 to receive the native startup changes; a runtime-only
online update does not replace the installed launcher or base supervisor.


### Submission checks and storage estimates

Settings and Blender submission checks no longer scan old render folders for
cleanup totals. Queue storage calculates its estimate in the background. Update
the queue host to fix this for existing add-ons; update the add-on for clearer
preflight errors. If it says no scene was uploaded, submission stopped before
sending the scene. If an upload was interrupted, check the queue before retrying
because the host may have accepted it. Do not reset the queue to recover.
