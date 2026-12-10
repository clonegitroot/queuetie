queuetie for Windows

Install Blender 4.5 or later, then extract the entire suite.
The manager and worker use the Python runtime included with Blender.

WORKSTATION: Open queuetie.exe, or choose queuetie from Start.
Use Start queuetie then Open Dashboard. Closing the window keeps the
manager running in the taskbar notification area. Right-click the queuetie
icon to reopen the launcher, quit, or opt in to Start at login. Login
startup runs in the background. Open Dashboard opens the browser on demand.
Start-queuetie-manager.cmd remains available for terminal use.
The queue lives in %LOCALAPPDATA%\queuetie\Queue by default.

WORKER: Double-click Start-queuetie-worker.cmd.
In your manager's dashboard, click Pair worker. Paste the copied link
into this launcher. On later launches, press Enter to reuse the link.

BLENDER: Go to Preferences > Get Extensions > Install from Disk and
select Install in Blender.zip. Submit from Output Properties > queuetie.

AFTER EFFECTS PILOT: Start a dedicated After Effects queue as described in
docs/AFTER_EFFECTS.md in the repository. In After Effects choose File > Scripts
> Run Script File and select Queuetie for After Effects.jsx.

If prompted, select blender.exe. You can also set QUEUETIE_BLENDER to its
full path. Set QUEUETIE_DATA to point the manager at an existing queue, or
QUEUETIE_CYCLES_DEVICE to choose a Cycles backend.
