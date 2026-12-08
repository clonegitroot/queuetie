<p align="center">
  <img src="docs/app-icon.png" alt="queuetie app icon" width="112">
</p>

<h1 align="center">queuetie</h1>

<p align="center"><strong>From the first test frame to the final render.</strong></p>
<p align="center">A Blender-first render manager for your workstation or a small LAN farm.</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="#what-you-can-do">Features</a> ·
  <a href="#the-render-queue">Dashboard</a> ·
  <a href="#documentation">Documentation</a>
</p>

---

Submit a scene from Blender, review a few frames, and send the full sequence to the machines you’ve paired. One dashboard shows what’s rendering, where it’s running, and which outputs are ready to review.

![Queuetie board with fourteen fictional render jobs across five status columns](docs/screenshots/queue-board.jpg)

*Queuetie 0.2.14 with a fictional studio queue and sample frames.*

## What you can do

| Your next task | How queuetie helps |
| --- | --- |
| **Check a shot before committing** | Render the first, middle, and last sample frames and inspect them in the browser. Promote the same scene snapshot to a full render. |
| **Put more machines to work** | Invite a workstation to join your team queue and contribute render capacity. Assign jobs automatically, to a named worker, or to a pool. |
| **Keep a shot moving** | Pause, resume, retry, or reassign work while keeping frames already published. Use Review and Done to track approval. |
| **Render from a shared file server** | Pick and check your local share in the folder browser. Add its path on the other operating systems so workers can resolve linked files when they render. |
| **Avoid redundant work** | Batch frames to reduce scene reloads. See measured frame times and batch suggestions. Publish PNG or OpenEXR sequences to your output folder. |

## Get started

[**Try the 0.2.14 testing release**](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.14) for automatic queue cleanup, secure worker setup, and render settings before you submit. The download table below links to stable 0.2.8.

The compact desktop dashboard has separate Queue, Workers, and Settings views. Jobs show progress and actions inline. Fixed frame tasks keep each chunk in one Blender process. Workers use their computer names by default and can be renamed. Open a rendered job’s output folder from the queue. Frame thumbnails are generated on demand and use a bounded cache.

Install queuetie on each workstation. One workstation hosts the team queue and invites the others from **Settings → Team access → Share with your team**. Teammates join from **Workers → This computer → Join another queue** and submit from Blender through their local queuetie endpoint. The team queue is available while its host is online.

| Platform | Download | Start the manager |
| --- | --- | --- |
| macOS | [macOS disk image](https://github.com/clonegitroot/queuetie/releases/download/v0.2.8/queuetie-macos.dmg) | Drag **queuetie.app** into Applications and open it |
| Windows | [Windows setup](https://github.com/clonegitroot/queuetie/releases/download/v0.2.8/queuetie-windows-setup.exe) | Open **queuetie** from Start. The desktop window controls the service and opens the dashboard |
| Linux | [Debian/Ubuntu package](https://github.com/clonegitroot/queuetie/releases/download/v0.2.8/queuetie-linux.deb) · [Portable archive](https://github.com/clonegitroot/queuetie/releases/download/v0.2.8/queuetie-linux.tar.gz) | Open **queuetie** from the app menu or run **./Start-Manager.sh** from the archive |

Install Blender 4.5 or later. Open **Preferences → Get Extensions → Install from Disk**, choose **Install in Blender.zip** from the suite, and enable Blender’s **Allow Online Access**. Save a scene, then choose **Output Properties → queuetie → Test Frames**.

The Mac package is ad hoc signed and the Windows installer is unsigned. [Installation, pairing, upgrades, and queue migration](docs/USER_GUIDE.md)

<details>
<summary>Windows desktop window</summary>

![The Windows queuetie desktop app with dashboard, start, Blender selection, and log controls](docs/screenshots/windows-workstation.png)

</details>

## The render queue

![Queuetie list with active jobs, frame previews, and work waiting to start](docs/screenshots/queue-list.jpg)

- **Queued and Rendering** show upcoming jobs, priorities, and in-flight work.
- **Review** gives completed test and production frames a place to wait for approval.
- **Done and Needs Attention** distinguish accepted work from paused, failed, and aborted jobs.

Collapse a job to its title and status, or open **Job details → Task progress** to see waiting frames, work assigned to each machine, and completed frames. Delete queue records from **Job details** while keeping files already delivered to an external output folder. Use the Workers panel to pair machines, manage pools, and check performance. Open **Settings → Rendering & files → Shared asset folders** to browse the local mount and map it to its equivalent paths on other computers. The same browser dashboard runs on all three platforms.

## Render modules

Blender is the default renderer. **Color Bars** is a bundled reference module that renders animated PNG sequences with Python alone. It exercises submission, worker execution, previews, and delivery without Blender. One queue uses one renderer selected by its operator. [Renderer adapter contract](render_modules/README.md)

The source tree also includes an opt-in **After Effects** pilot for PNG sequences on a dedicated queue. [Pilot setup and limitations](docs/AFTER_EFFECTS.md)

## Documentation

- [User guide](docs/USER_GUIDE.md) for installation, the dashboard, worker pairing, shared storage, updates, and migration.
- [Troubleshooting](docs/TROUBLESHOOTING.md) for submissions, offline workers, missing assets, outputs, and updates.
- [Studio deployment](deploy/studio/README.md) for authenticated multi-user access, worker TLS, and the optional Kubernetes recovery deployment.
- [Build and release guide](docs/RELEASING.md) for validation, packaging, GitHub releases, and the Vibes project.
- [Architecture](docs/ARCHITECTURE.md), [roadmap](docs/ROADMAP.md), and [progress](docs/PROGRESS.md) for the MVP audit and consolidation plan.

[Release notes and all downloads](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.8)


## License

Queuetie’s original standalone software is [source-available](LICENSE). Use it for your own work or inside your studio, including paid client renders. You can share copies for free under the same terms. Selling copies or paid access requires a written agreement from David Sattler. Organizations with more than US $2 million in consolidated annual revenue also need a written agreement.

The Blender extension and its bundled source modules are offered separately under [GPL-3.0-or-later](https://opensource.org/license/gpl-3-0). Earlier license grants continue under their original terms.
