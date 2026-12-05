queuetie for Windows

Install Blender 4.5 or later, then extract the entire suite.
The manager and worker use the Python runtime included with Blender.

MANAGER: Double-click Start-queuetie-manager.cmd.
The dashboard opens at http://127.0.0.1:8765. Keep the manager window open.
The queue lives in %LOCALAPPDATA%\queuetie\Queue by default.

WORKER: Double-click Start-queuetie-worker.cmd.
In your manager's dashboard, click Pair worker. Paste the copied link
into this launcher. On later launches, press Enter to reuse the link.

BLENDER: Go to Preferences > Get Extensions > Install from Disk and
select Install in Blender.zip. Submit from Output Properties > queuetie.

If prompted, select blender.exe. You can also set QUEUETIE_BLENDER to its
full path. Set QUEUETIE_DATA to point the manager at an existing queue, or
QUEUETIE_CYCLES_DEVICE to choose a Cycles backend.
