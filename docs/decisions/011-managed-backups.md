# 011 · Managed backups and guided restore

The queue host dashboard creates manual backups in a new folder chosen by its administrator. The manager takes a consistent copy when rendering, uploads, and publication are idle. It holds new queue changes during the copy, captures SQLite with its backup interface, and reuses the stopped-copy service for independent files and internal hard links. Pending publication must settle before the copy. Disposable preview cache and desktop updater state are excluded.

The copy includes projects, assets, queue-owned outputs, Analytics, and host and team access settings. External outputs remain at their original destinations and need separate backups. Store copies in a private location. The catalog belongs to the source queue and records only newly managed backups.

Each backup records file checksums and shared file identities. Restore compares the staged copy with that inventory and checks its SQLite database, project files and renderer integration before publishing it. Queue-owned output paths follow the restored folder, including when a backup has moved. The backup marker prevents starting the backup itself as a live queue.

Restore creates a new folder. The administrator switches queues through the existing launcher or queue path setting. Use the dashboard to check a known managed backup folder if the original catalog is unavailable. The existing stopped-copy command can also restore a managed backup without that catalog. A copy interrupted during publication carries an incomplete marker and cannot be restored.

The backup catalog is an additive table under schema 4. An older runtime ignores it. Use a matching renderer integration and backup-aware manager when restoring. Automatic scheduling and rotation belong to the next milestone.
