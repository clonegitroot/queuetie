<p align="center"><img src="docs/app-icon.png" alt="queuetie app icon" width="104"></p>

# queuetie

**Queue your renders. Put your spare computers to work.**

queuetie is a local-first render manager for artists and small studios. Send a job from Blender, review test frames in the dashboard, and keep track of the render through delivery. Start on one computer and bring in more Macs, Windows PCs, or Linux machines as you need them.

[Features](#features) · [Download](#download) · [Render your first shot](#get-started) · [Add computers](#working-together)

## Features

| What you want to do | How queuetie helps |
| --- | --- |
| **Send a render from Blender** | Queue a frame range from your open project. Review test frames before sending the full animation. |
| **Check motion with a quick draft** | Render the selected range with fewer samples and lower resolution. Adjust a preset or save your own across the queue; drafts stay separate from final frames. |
| **See what needs attention** | Check what’s rendering, why a job is waiting, and which machine has which frames. Find previews, output paths, and logs in the job card. |
| **Put a spare computer to work** | Discover a host on your local network and pair from the dashboard. Lend rendering power while keeping your own queue and submissions local. |
| **Share a long render across machines** | Smart task sizing uses recent render times. Compatible workers can join a job in progress. A machine that finishes its share can help with the remaining frames before moving to the next job. |
| **Pick up after an interruption** | Retry the remaining frames from the queue and open or copy the output location from Job details. |

![A fictional render queue showing jobs grouped by status](docs/screenshots/queue-board.jpg)

*Queue board with fictional jobs. Open a job for task progress, render settings, and output.*

## Download

**0.6.7 manager recovery hotfix.** Windows reopens its existing launcher, busy managers remain discoverable, and concurrent starts wait safely for the current owner. Worker-list requests no longer write notifications while loading the dashboard. Blender submission checks no longer scan old render folders or hold upload admission during cleanup inventory. Use the matching Windows Setup for the native startup changes. Includes the 0.6.6 updater package correction.

The Queue dashboard groups job status, progress, and customizable shortcuts. Open Job details for render estimates, tasks, output, and job actions.

**Before upgrading** back up the stopped queue and external outputs. Use new versioned filenames on compatible storage. When requeueing, keep verified frames or explicitly overwrite the selected range. For jobs that need Blender File Output nodes, review the pass paths before choosing the explicit retry option. [Migration notes](https://github.com/clonegitroot/queuetie/blob/v0.5.0/docs/decisions/007-delivery-protection.md)

**Super Smart** is an opt-in scheduling mode for Blender animations. It learns from frames that count toward the final render. Open **Job details → Tasks** to inspect frame complexity, worker assignments and timing forecasts.

**New in 0.6.5.** Mark jobs finished even when rendered frames have been deleted or delivery cannot be checked. All finished jobs can be archived manually or under the saved automatic schedule, including unverified and queue-only jobs. Archiving keeps frames and history.

**New in 0.6.4.** Queue draft animations from Blender or an existing dashboard job. Use shared custom presets with relative or fixed resolution and samples, keep each draft in a separate `_prev` folder, and queue the full-quality render afterward. Cycles and Eevee are supported. Update the manager, Blender extension and preview workers together.

**New in 0.6.3.** Paired computers recover their team queue after an IP change using the saved host identity. Update the host and joined workstations, then allow private-network access. Existing saved pairings and memberships are preserved. Physical network acceptance remains open.

**0.6.1 hotfix.** Queue and Settings refreshes stay responsive while delivery badges update in the background. Archive and cleanup still check file ownership before changing inputs.

**New in 0.6.0.** See what uses queue storage, preview cleanup, and archive finished jobs to release saved projects. Analytics keeps render history after jobs are removed. Managed backups can run on a schedule when the queue is idle.

The **0.6.7 release** includes a manager and worker launcher. See [Render integrations](#render-integrations) for setup and platform requirements.

| Platform | Download | Open queuetie |
| --- | --- | --- |
| macOS | [Disk image](https://github.com/clonegitroot/queuetie/releases/download/v0.6.7/queuetie-macos.dmg) | Drag queuetie to Applications |
| Windows | [Setup](https://github.com/clonegitroot/queuetie/releases/download/v0.6.7/queuetie-windows-setup.exe) | Choose queuetie from Start |
| Linux | [Debian/Ubuntu package](https://github.com/clonegitroot/queuetie/releases/download/v0.6.7/queuetie-linux.deb) · [Portable archive](https://github.com/clonegitroot/queuetie/releases/download/v0.6.7/queuetie-linux.tar.gz) | Open queuetie from the app menu or run `Start-Manager.sh` |

[Release notes and all downloads](https://github.com/clonegitroot/queuetie/releases/tag/v0.6.7) · [Standalone Blender extension](https://github.com/clonegitroot/queuetie/releases/download/v0.6.7/queuetie-0.6.7.zip)

### QNAP studio preview

Use Container Station to host the queue on an x86-64 QNAP such as the TS-1685. The preview includes a private HTTPS dashboard, persistent queue storage, and a separate folder for delivered renders. Download the [QNAP image](https://github.com/clonegitroot/queuetie/releases/download/v0.3.4/queuetie-studio-qnap-amd64-legacy.tar.gz) and [Compose file](https://github.com/clonegitroot/queuetie/releases/download/v0.3.4/compose.yaml), then follow the [QNAP guide](https://github.com/clonegitroot/queuetie/blob/v0.6.7/deploy/qnap/README.md).

Open **Settings → Updates → Check for updates** to install a compatible runtime. On the local desktop, **On this computer** shows launcher and Blender add-on versions. Update the macOS or standard Windows launcher there and download the matching Blender ZIP. [Update instructions](docs/USER_GUIDE.md#install-manager-updates-from-the-dashboard)

**Queue backup and restore** copies a stopped queue to a new folder. Use the launcher on macOS and Windows or **queuetie Queue Backup** on Linux.

The macOS build is locally signed and unnotarized. Windows setup is unsigned. If you’re upgrading, stop the manager and back up your queue first. [Install and upgrade guide](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/USER_GUIDE.md)

## Get started

Choose the integration for your creative app. For After Effects, follow the [pilot setup](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/AFTER_EFFECTS.md). For Blender 4.5 or later:

1. **Start queuetie.** Open the dashboard and leave the manager running.
2. **Install the Blender extension.** In Blender, go to **Preferences → Get Extensions → Install from Disk** and choose **Install in Blender.zip** from your suite. Enable **Allow Online Access**.
3. **Send a test.** Save your scene and choose **Output Properties → queuetie → Test Frames**. Pick a priority and a task size or use the queue defaults.
4. **Review and render.** Open a frame in the dashboard. When the shot looks right, choose **Queue full render** to render from the same scene snapshot. You can also send a full render straight from Blender.

## The render queue

Use **List** for frame previews and job controls, or **Board** to see which shots are waiting, rendering, ready to review, done, or need attention.

- **Handle a deadline change.** Change priority directly on a job. Open **Render settings** to adjust frames per task. Active tasks finish before the new task size applies.
- **Keep the frames you have.** Pause, resume, or retry a job while keeping verified frames. Blender full renders can deliver PNG or single-layer OpenEXR to the output path you chose in the scene.
- **Render with missing links.** In Shared paths mode, enable **Ignore missing linked assets** when queuing a Blender render. Review test frames for missing textures or objects.
- **Find a missing input.** In Blender, use **Check linked assets** to check local files and shared folders mapped on the manager. **Find in Scene** selects objects using the reported asset.

![queuetie list with active jobs, frame previews, and queued work](docs/screenshots/queue-list.jpg)

## Working together

Save your home, studio, and agency queues once, then switch from **Queue connection** in the dashboard header. **Work in a team queue** switches the dashboard and submissions to the team. **Lend this computer only** keeps them local while the computer renders for another queue.

Paired HTTPS computers can recover their saved queue after an IP change on the
same reachable private network. The queue keeps its identity and memberships;
**Workers → This computer** offers retry and connection details. Both host and
client need the recovery-capable runtime. See the [network-change guide](docs/USER_GUIDE.md#reconnect-after-changing-networks).

The **manager** hosts the queue. A **worker** is another computer that renders frames from it. Start on one computer and add workers whenever you have spare machines.

1. On the manager, open **Settings → Network & pairing → Secure worker connections**. Choose **Set up secure pairing**, then restart queuetie once active jobs finish.
2. On the second computer choose **Workers → Lend this computer** and select the host. Compare the characters in **Nearby workers** on the host. Approve only a match and enter the eight-digit passcode on the lending computer. Windows creates its own certificate automatically. **Pair worker** still works by link.
3. For projects with external textures or libraries, map the same shared folder across operating systems under **Settings → Rendering & files → Shared asset folders**.

Invite collaborators through **Settings → Team access** when they need to see or use the dashboard. [Pairing and shared folders](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/USER_GUIDE.md)

## Queue storage

Open **Settings → Queue storage** to see queue usage, preview cleanup, and manage job archiving. Archive one job from its **Job actions** menu or review a selection with **Archive jobs** in Settings. Archiving releases the saved project and unshared snapshot assets after queuetie verifies the delivered frames outside the queue. Job details and Analytics remain available. Jobs marked **Queue only** stay intact and can be found with the **Queue only** filter.

New queues automatically archive eligible, finished jobs after 30 days. Change the period or enter 0 to turn it off. Existing queues with legacy retention pause that schedule until you review the new archiving policy. Permanent deletion is an explicit job action.

Use **Queue storage → Backups** on the queue host dashboard to make a manual backup while the queue is idle. Verify and restore the copy to a new folder before switching queues. Keep backups private and back up externally delivered files separately.

To use another drive, stop the manager and choose **Choose Queue Folder** on macOS or Windows. Select a complete stopped-queue copy to carry your jobs across. Linux and server setups can set `QUEUETIE_DATA`. [Storage and migration guide](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/USER_GUIDE.md#keep-your-queue-folder-manageable)

## Render integrations

- **Blender** supports test frames and full PNG or OpenEXR sequences. Install the extension from the suite or the standalone download.
- **After Effects** has a PNG-sequence pilot for self-contained compositions with independently renderable frames. Run the supplied submission script from **File → Scripts → Run Script File** once the dedicated pilot queue is running. [After Effects setup and supported versions](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/AFTER_EFFECTS.md)

Building support for another application? Start with [the renderer adapter guide](https://github.com/clonegitroot/queuetie/blob/v0.6.7/render_modules/README.md), the Color Bars example, and the reusable prompt for AI coding assistants.

## Documentation

- [Using queuetie](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/USER_GUIDE.md) · [Troubleshooting](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/TROUBLESHOOTING.md) · [Report an issue](https://github.com/clonegitroot/queuetie/issues)
- [Studio deployment](https://github.com/clonegitroot/queuetie/blob/v0.6.7/deploy/studio/README.md) · [Architecture](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/ARCHITECTURE.md) · [Testing](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/TESTING.md)
- [Current development source](https://github.com/clonegitroot/queuetie/tree/v0.6.7) · [Roadmap](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/ROADMAP.md) · [Progress](https://github.com/clonegitroot/queuetie/blob/v0.6.7/docs/PROGRESS.md)

## License

queuetie’s original standalone software is [source-available](LICENSE). You can use it for paid client work and share it for free under the same terms. Selling copies or paid access requires written permission from David Sattler. Organizations with more than US $2 million in consolidated annual revenue also need a written agreement.

The Blender extension and its bundled source modules use [GPL-3.0-or-later](https://opensource.org/license/gpl-3-0). Earlier license grants continue under their original terms.
