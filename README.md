<p align="center"><img src="docs/app-icon.png" alt="Queuetie app icon" width="104"></p>

# Queuetie

**Send a shot to render. Keep your workstation free for the next one.**

Queuetie is a local render queue for independent artists and small studios. Send a Blender scene to the queue, review a few frames, and render the full shot on your computer or on other Macs, Windows PCs, and Linux machines on your network.

[Download](#download) · [Render your first shot](#get-started) · [Add computers](#working-together) · [Guides and integration](#documentation)

![Queuetie board showing 14 fictional jobs across queued, rendering, review, done, and needs attention](docs/screenshots/queue-board.jpg)

*Queuetie 0.2.14 board view with 14 fictional production jobs.*

## Download

The **0.2.16 release** includes the workflow shown here. Each full suite comes with the manager, a worker launcher, and the Blender extension. Start with **Blender 4.5 or later**.

| Platform | Download | Open Queuetie |
| --- | --- | --- |
| macOS | [Disk image](https://github.com/clonegitroot/queuetie/releases/download/v0.2.16/queuetie-macos.dmg) | Drag Queuetie to Applications |
| Windows | [Setup](https://github.com/clonegitroot/queuetie/releases/download/v0.2.16/queuetie-windows-setup.exe) | Choose Queuetie from Start |
| Linux | [Debian/Ubuntu package](https://github.com/clonegitroot/queuetie/releases/download/v0.2.16/queuetie-linux.deb) · [Portable archive](https://github.com/clonegitroot/queuetie/releases/download/v0.2.16/queuetie-linux.tar.gz) | Open Queuetie from the app menu or run `Start-Manager.sh` |

[Release notes and all downloads](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.16) · [Standalone Blender extension](https://github.com/clonegitroot/queuetie/releases/download/v0.2.16/queuetie-0.2.16.zip)

**Smart task sizing** gives a sole render machine all remaining frames and weights multi-worker splits using recent frame times. Windows Auto mode uses the enabled Cycles devices from Blender Preferences when available.

The macOS build is locally signed and unnotarized. Windows setup is unsigned. If you’re upgrading, stop the manager and back up your queue first. [Install and upgrade guide](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/USER_GUIDE.md)

## Get started

1. **Start Queuetie.** Open the dashboard and leave the manager running.
2. **Install the Blender extension.** In Blender, go to **Preferences → Get Extensions → Install from Disk** and choose **Install in Blender.zip** from your suite. Enable **Allow Online Access**.
3. **Send a test.** Save your scene and choose **Output Properties → queuetie → Test Frames**. Pick a priority and a task size or use the queue defaults.
4. **Review and render.** Open a frame in the dashboard. When the shot looks right, choose **Queue full render** to render from the same scene snapshot. You can also send a full render straight from Blender.

## The render queue

Use **List** for frame previews and job controls, or **Board** to see which shots are waiting, rendering, ready to review, done, or need attention.

- **Handle a deadline change.** Edit priority or frames per task under **Render settings**. Active tasks finish before the new task size applies.
- **Keep the frames you have.** Pause, resume, or retry a job while keeping verified frames. Blender full renders can deliver PNG or single-layer OpenEXR to the output path you chose in the scene.
- **Render with missing links.** In Shared paths mode, enable **Ignore missing linked assets** when queuing a Blender render. Review test frames for missing textures or objects.
- **Find a missing input.** In Blender, use **Check linked assets** to check local files and shared folders mapped on the manager. **Find in Scene** selects objects using the reported asset.

![Queuetie list with active jobs, frame previews, and queued work](docs/screenshots/queue-list.jpg)

## Working together

The **manager** hosts the queue. A **worker** is another computer that renders frames from it. Start on one computer and add workers whenever you have spare machines.

1. On the manager, open **Settings → Network & pairing → Secure worker connections**. Choose **Set up secure pairing**, then restart Queuetie once active jobs finish.
2. In **Workers**, choose **Pair worker**. Paste the new link into the worker launcher on the other computer. Updated launchers verify the host automatically.
3. For projects with external textures or libraries, map the same shared folder across operating systems under **Settings → Rendering & files → Shared asset folders**.

Invite collaborators through **Settings → Team access** when they need to see or use the dashboard. [Pairing and shared folders](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/USER_GUIDE.md)

## Queue storage

Open **Settings → Rendering & files → Advanced rendering → Queue storage** to choose how long Queuetie keeps temporary files and finished jobs. Finished-job cleanup is off until you enable it. It removes the accepted job, its uploaded scene, and frames stored only in the queue. Files delivered to a separate output folder stay there.

To use another drive, stop the manager and choose **Choose Queue Folder** on macOS or Windows. Select a complete stopped-queue copy to carry your jobs across. Linux and server setups can set `QUEUETIE_DATA`. [Storage and migration guide](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/USER_GUIDE.md#keep-your-queue-folder-manageable)

## Render integrations

**Blender** is the main workflow. **After Effects** has a separate PNG-sequence pilot for self-contained compositions with independently renderable frames. Run **Queuetie for After Effects.jsx** from **File → Scripts → Run Script File** once the dedicated pilot queue is running. [After Effects setup and supported versions](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/AFTER_EFFECTS.md)

Building support for another application? Start with [the renderer adapter guide](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/render_modules/README.md), the Color Bars example, and the reusable prompt for AI coding assistants.

## Documentation

- [Using Queuetie](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/USER_GUIDE.md) · [Troubleshooting](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/TROUBLESHOOTING.md) · [Report an issue](https://github.com/clonegitroot/queuetie/issues)
- [Studio deployment](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/deploy/studio/README.md) · [Architecture](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/ARCHITECTURE.md) · [Testing](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/TESTING.md)
- [Current development source](https://github.com/clonegitroot/queuetie/tree/release/0.2.16) · [Roadmap](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/ROADMAP.md) · [Progress](https://github.com/clonegitroot/queuetie/blob/release/0.2.16/docs/PROGRESS.md)

## License

Queuetie’s original standalone software is [source-available](LICENSE). You can use it for paid client work and share it for free under the same terms. Selling copies or paid access requires written permission from David Sattler. Organizations with more than US $2 million in consolidated annual revenue also need a written agreement.

The Blender extension and its bundled source modules use [GPL-3.0-or-later](https://opensource.org/license/gpl-3-0). Earlier license grants continue under their original terms.
