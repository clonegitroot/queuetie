queuetie for Mac

1. Install Blender 4.5 or later.
2. Open queuetie.app to host the queue. Choose Open Dashboard when needed.
   Close the window to keep the queue running in the menu bar. Use the
   queuetie menu bar icon to show the launcher, open the dashboard or quit.
   Use Setup and diagnostics > Start at login to opt in to starting the
   manager when you sign in. The browser opens only when requested.
3. To use this Mac as a worker, click Start Worker in queuetie.app or open Start Worker.command in the ZIP and paste
   the link from Pair worker in the manager dashboard.
4. In Blender, open Preferences > Get Extensions > Install from Disk,
   then select Install in Blender.zip.

AFTER EFFECTS PILOT: Start a dedicated After Effects queue as described in
docs/AFTER_EFFECTS.md in the repository. Open Queuetie for After Effects.jsx
through After Effects > File > Scripts > Run Script File.

New installations store their queue in Library/Application Support/queuetie/Queue.
To reuse an existing queue, stop the old manager, open the app, stop its manager
and select the existing data folder using Choose Queue Folder. Then start it.

The Mac build is signed locally and has no Apple notarization. This package is
for local testing. The repository also supports running the manager in a terminal.
