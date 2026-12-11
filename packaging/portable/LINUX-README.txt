queuetie for Linux

Install a standalone Blender 4.5 or later and extract the complete archive.
The manager and worker use Blender's bundled Python.

Run ./Start-Manager.sh in a terminal to start the manager.
Open http://127.0.0.1:8765 if your browser doesn't open automatically.
Keep the terminal open while the manager is running.

Run ./Start-Worker.sh in a terminal to add this machine as a worker.
In the manager dashboard, click Pair worker. Paste the link and press Enter.
On later launches, press Enter to reuse the link.

In Blender, use Preferences > Get Extensions > Install from Disk and
select Install in Blender.zip. Submit from Output Properties > queuetie.

If Blender is not on PATH, enter its executable path when prompted or
set QUEUETIE_BLENDER before launching. The manager stores its queue below
${XDG_DATA_HOME:-$HOME/.local/share}/queuetie/Queue. Set QUEUETIE_DATA to
use an existing queue, or QUEUETIE_CYCLES_DEVICE to choose a Cycles backend.

For graphical queue backup or restore, stop the manager and open
Queue-Backup.sh. The tool uses Zenity. Choose a new folder for the copy.
The launcher uses a verified restore on its next start unless QUEUETIE_DATA
points to a different queue. Back up files delivered outside the queue
separately.
