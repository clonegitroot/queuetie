# Linux desktop queue-copy dialogs

Use Zenity to present the stopped-queue copy workflow on Linux desktops. The
portable manager currently opens a browser and uses Blender's bundled Python.
That Python does not provide a desktop dialog toolkit. The copy service needs
to run while the queue manager is stopped, so the existing dashboard cannot
provide the whole workflow on its own.

The Debian package recommends Zenity for this separate desktop entry.
Portable users can use the same entry where Zenity is available. The manager,
worker and headless workflows retain their existing dependencies and entry
points. Both the Windows launcher and the Linux tool delegate to the same
locked, integrity-checked copy service already exposed by the CLI.

Existing Linux installations keep their queue selection. A successful
graphical restore records a new, absolute queue path in the user's queuetie
data directory. An explicit `QUEUETIE_DATA` setting takes precedence.
No queue data is converted and the source and backup stay available.
