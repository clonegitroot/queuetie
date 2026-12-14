# 007 · Protect existing deliveries in 0.4 development

The audit reproduced D01, D05 and D07. Serial jobs can still overwrite files, Blender can write undeclared passes and closing partial work can trigger expiry.

Use a same-directory hard link from the synced journaled stage for atomic create-only publication. On collision keep the existing file. If links are unavailable, fail delivery safely. No automatic replacement or copy-over fallback. Retain the identity-based crash recovery path. Versioned paths are the replacement workflow for this build.

Before admitting missing Blender frames, inspect the saved scene and node groups using the manager executable. Reject File Output nodes conservatively, including unused groups. This adds a scene open on replanning. Worker-side defense and qualification of linked scenes remain open.

Record explicit acceptance in a nullable jobs.accepted_at column under the existing schema 4 additive migration. Existing Finished rows have unknown consent and stay out of automatic cleanup. No wire changes. Back up stopped queues and external outputs separately. Disable automatic retention before rollback because older runtimes ignore the column and permit replacement. Drain before any switch.

## Windows compatibility follow-up

WinError 1 was reported while linking a synced stage on a Windows output drive. For Windows errors 1 and 50 only, use same-directory os.rename, which fails if the destination exists on Windows. Keep the identity journal and grant fence. Never use replacing rename on POSIX. Other permission failures remain visible. No migration. Retry retained receipts through the existing queue controls.

Blender inspection now walks the render scene's compositor and nested enabled groups. Unused groups and muted nodes are excluded. Explicit node detection identifies the tree and node. Other failures direct operators to the inspection log.

For compatibility with 0.3.5, administrators can explicitly resume a job blocked by the compositor check, including the original 0.4.0 error. The additive jobs.allow_file_outputs flag defaults to zero. The exception stays with that job across restarts and retries. Direct Blender outputs bypass the publication journal and may overwrite files. Ordinary retry keeps the check for unapproved jobs.
