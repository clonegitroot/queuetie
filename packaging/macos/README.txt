queuetie for Mac

1. Install Blender 4.5 or later.
2. Open queuetie.app to host the queue. It opens the local dashboard.
3. To use this Mac as a worker, click Start Worker in queuetie.app or open Start Worker.command in the ZIP and paste
   the link from Pair worker in the manager dashboard.
4. In Blender, open Preferences > Get Extensions > Install from Disk,
   then select Install in Blender.zip.

New installations store their queue in Library/Application Support/queuetie/Queue.
To reuse an existing queue, stop the old manager, open the app, stop its manager
and select the existing data folder using Choose Queue Folder. Then start it.

The Mac build is signed locally and has no Apple notarization. This package is
for local testing. The repository also supports running the manager in a terminal.
