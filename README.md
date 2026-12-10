<p align="center"><img src="docs/app-icon.png" alt="queuetie app icon" width="104"></p>

# queuetie

**Send a shot to render. Keep your workstation free for the next one.**

queuetie is a local-first render manager for creatives. Queue renders from Blender or After Effects and put the Macs, Windows PCs, and Linux machines you already have to work. Available platforms and render options depend on the integration.

[Download](#download) · [Render your first shot](#get-started) · [Add computers](#working-together) · [Guides and integration](#documentation)

![queuetie board showing 14 fictional jobs across queued, rendering, review, done, and needs attention](docs/screenshots/queue-board.jpg)

*queuetie 0.2.14 board view with 14 fictional production jobs.*

## Download

The **0.2.18 release** includes a manager and worker launcher. See [Render integrations](#render-integrations) for setup and platform requirements.

| Platform | Download | Open queuetie |
| --- | --- | --- |
| macOS | [Disk image](https://github.com/clonegitroot/queuetie/releases/download/v0.2.18/queuetie-macos.dmg) | Drag queuetie to Applications |
| Windows | [Setup](https://github.com/clonegitroot/queuetie/releases/download/v0.2.18/queuetie-windows-setup.exe) | Choose queuetie from Start |
| Linux | [Debian/Ubuntu package](https://github.com/clonegitroot/queuetie/releases/download/v0.2.18/queuetie-linux.deb) · [Portable archive](https://github.com/clonegitroot/queuetie/releases/download/v0.2.18/queuetie-linux.tar.gz) | Open queuetie from the app menu or run `Start-Manager.sh` |

[Release notes and all downloads](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.18) · [Standalone Blender extension](https://github.com/clonegitroot/queuetie/releases/download/v0.2.18/queuetie-0.2.18.zip)

### Home studio preview

[Download the 0.2.19 prerelease](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.19-preview.1) for the manager-only QNAP configuration, Wake-on-LAN, worker restart and keep-awake controls, and local staging of packed Blender projects for VPN delivery. Use matching workstation and Blender extension builds. The exact image still needs an import test on physical QTS.

### QNAP studio preview

Use Container Station on an x86-64 QNAP such as the TS-1685. Studio runs the queue over authenticated HTTPS. Connected workstations can render directly into mapped project shares while the NAS manages delivery. Get the matching image and Compose file from [GitHub Releases](https://github.com/clonegitroot/queuetie/releases) and follow the [QNAP guide](deploy/qnap/README.md).

The studio manager can install compatible releases from **Settings → App updates → Check for updates**. Desktop dashboards display release notes and link to the platform installers.

**Smart task sizing** gives a sole render machine all remaining frames and weights multi-worker splits using recent frame times. Windows Auto mode uses the enabled Cycles devices from Blender Preferences when available.

The macOS build is locally signed and unnotarized. Windows setup is unsigned. If you’re upgrading, stop the manager and back up your queue first. [Install and upgrade guide](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/USER_GUIDE.md)

## Get started

Choose the integration for your creative app. For After Effects, follow the [pilot setup](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/AFTER_EFFECTS.md). For Blender 4.5 or later:

1. **Start queuetie.** Open the dashboard and leave the manager running.
2. **Install the Blender extension.** In Blender, go to **Preferences → Get Extensions → Install from Disk** and choose **Install in Blender.zip** from your suite. Enable **Allow Online Access**.
3. **Send a test.** Save your scene and choose **Output Properties → queuetie → Test Frames**. Pick a priority and a task size or use the queue defaults.
4. **Review and render.** Open a frame in the dashboard. When the shot looks right, choose **Queue full render** to render from the same scene snapshot. You can also send a full render straight from Blender.

## The render queue

Use **List** for frame previews and job controls, or **Board** to see which shots are waiting, rendering, ready to review, done, or need attention.

- **Handle a deadline change.** Edit priority or frames per task under **Render settings**. Active tasks finish before the new task size applies.
- **Keep the frames you have.** Pause, resume, or retry a job while keeping verified frames. Blender full renders can deliver PNG or single-layer OpenEXR to the output path you chose in the scene.
- **Render with missing links.** In Shared paths mode, enable **Ignore missing linked assets** when queuing a Blender render. Review test frames for missing textures or objects.
- **Find a missing input.** In Blender, use **Check linked assets** to check local files and shared folders mapped on the manager. **Find in Scene** selects objects using the reported asset.

![queuetie list with active jobs, frame previews, and queued work](docs/screenshots/queue-list.jpg)

## Working together

Save your home, studio, and agency queues once, then switch from **Queue connection** in the dashboard header. **Work in a team queue** switches the dashboard and submissions to the team. **Lend this computer only** keeps them local while the computer renders for another queue.

The **manager** hosts the queue. A **worker** is another computer that renders frames from it. Start on one computer and add workers whenever you have spare machines.

1. On the manager, open **Settings → Network & pairing → Secure worker connections**. Choose **Set up secure pairing**, then restart queuetie once active jobs finish.
2. In **Workers**, choose **Pair worker**. Paste the new link into the worker launcher on the other computer. Updated launchers verify the host automatically.
3. For projects with external textures or libraries, map the same shared folder across operating systems under **Settings → Rendering & files → Shared asset folders**.

Invite collaborators through **Settings → Team access** when they need to see or use the dashboard. [Pairing and shared folders](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/USER_GUIDE.md)

## Queue storage

Open **Settings → Rendering & files → Advanced rendering → Queue storage** to choose how long queuetie keeps temporary files and finished jobs. Finished-job cleanup is off until you enable it. It removes the accepted job, its uploaded scene, and frames stored only in the queue. Files delivered to a separate output folder stay there.

To use another drive, stop the manager and choose **Choose Queue Folder** on macOS or Windows. Select a complete stopped-queue copy to carry your jobs across. Linux and server setups can set `QUEUETIE_DATA`. [Storage and migration guide](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/USER_GUIDE.md#keep-your-queue-folder-manageable)

## Render integrations

- **Blender** supports test frames and full PNG or OpenEXR sequences. Install the extension from the suite or the standalone download.
- **After Effects** has a PNG-sequence pilot for self-contained compositions with independently renderable frames. Run the supplied submission script from **File → Scripts → Run Script File** once the dedicated pilot queue is running. [After Effects setup and supported versions](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/AFTER_EFFECTS.md)

Building support for another application? Start with [the renderer adapter guide](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/render_modules/README.md), the Color Bars example, and the reusable prompt for AI coding assistants.

## Documentation

- [Using queuetie](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/USER_GUIDE.md) · [Troubleshooting](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/TROUBLESHOOTING.md) · [Report an issue](https://github.com/clonegitroot/queuetie/issues)
- [Studio deployment](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/deploy/studio/README.md) · [Architecture](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/ARCHITECTURE.md) · [Testing](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/TESTING.md)
- [Current development source](https://github.com/clonegitroot/queuetie/tree/release/0.2.18) · [Roadmap](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/ROADMAP.md) · [Progress](https://github.com/clonegitroot/queuetie/blob/release/0.2.18/docs/PROGRESS.md)

## License

queuetie’s original standalone software is [source-available](LICENSE). You can use it for paid client work and share it for free under the same terms. Selling copies or paid access requires written permission from David Sattler. Organizations with more than US $2 million in consolidated annual revenue also need a written agreement.

The Blender extension and its bundled source modules use [GPL-3.0-or-later](https://opensource.org/license/gpl-3-0). Earlier license grants continue under their original terms.
