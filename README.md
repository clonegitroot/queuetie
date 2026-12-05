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

![The queuetie dashboard with fictional render jobs, frame previews, and worker controls](docs/screenshots/dashboard.jpg)

*Dashboard from queuetie 0.2.4 with a fictional queue and reference-renderer frames.*

## What you can do

| Your next task | How queuetie helps |
| --- | --- |
| **Check a shot before committing** | Render the first, middle, and last sample frames and inspect them in the browser. Promote the same scene snapshot to a full render. |
| **Put more machines to work** | Pair a macOS, Windows, or Linux worker using one link. Assign jobs automatically, to a named worker, or to a pool. |
| **Keep a shot moving** | Pause, resume, retry, or reassign work while keeping frames already published. Use Review and Done to track approval. |
| **Render from a shared file server** | Map the same folder to each platform’s path. Blender flags external files outside the mapped roots before submission. |
| **Avoid redundant work** | Batch frames to reduce scene reloads. See measured frame times and batch suggestions. Publish PNG or OpenEXR sequences to your output folder. |

## Get started

The dashboard has separate Queue, Workers, and Settings views. Workers use their computer names by default and can be renamed. Open a rendered job’s output folder from the queue. Frame thumbnails are generated on demand and use a bounded cache.

Download the package for the machine that will host your queue. Each suite includes the manager, a LAN worker, and the same Blender extension.

| Platform | Download | Start the manager |
| --- | --- | --- |
| macOS | [macOS disk image](https://github.com/clonegitroot/queuetie/releases/download/v0.2.5/queuetie-macos.dmg) | Drag **queuetie.app** into Applications and open it |
| Windows | [Windows setup](https://github.com/clonegitroot/queuetie/releases/download/v0.2.5/queuetie-windows-setup.exe) | Open **queuetie Manager** from Start |
| Linux | [Debian/Ubuntu package](https://github.com/clonegitroot/queuetie/releases/download/v0.2.5/queuetie-linux.deb) · [Portable archive](https://github.com/clonegitroot/queuetie/releases/download/v0.2.5/queuetie-linux.tar.gz) | Open **queuetie Manager** from the app menu or run **./Start-Manager.sh** from the archive |

Install Blender 4.5 or later. Open **Preferences → Get Extensions → Install from Disk**, choose **Install in Blender.zip** from the suite, and enable Blender’s **Allow Online Access**. Save a scene, then choose **Output Properties → queuetie → Test Frames**.

The Mac package is ad hoc signed. This is a private validation release, so downloads require GitHub access. [Installation, pairing, upgrades, and queue migration](docs/USER_GUIDE.md)

## The render queue

- **Queued and Rendering** show upcoming jobs, priorities, and in-flight work.
- **Review** gives completed test and production frames a place to wait for approval.
- **Done and Needs Attention** distinguish accepted work from paused, failed, and aborted jobs.

Open a job to view frames, render logs, and activity. Use the Workers panel to pair machines, manage pools, map shared folders, and check performance. The same browser dashboard runs on all three platforms.

## Render modules

Blender is the default renderer. **Color Bars** is a bundled reference module that renders animated PNG sequences with Python alone. It exercises submission, worker execution, previews, and delivery without Blender. One queue uses one renderer selected by its operator. [Renderer adapter contract](render_modules/README.md)

## Documentation

- [User guide](docs/USER_GUIDE.md) for installation, the dashboard, worker pairing, shared storage, updates, and migration.
- [Troubleshooting](docs/TROUBLESHOOTING.md) for submissions, offline workers, missing assets, outputs, and updates.
- [Studio deployment](deploy/studio/README.md) for authenticated multi-user access, worker TLS, and the optional Kubernetes recovery deployment.
- [Build and release guide](docs/RELEASING.md) for validation, packaging, GitHub releases, and the Vibes project.

[Release notes and all downloads](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.5)
