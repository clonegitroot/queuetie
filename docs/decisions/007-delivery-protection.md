# 007 · Protect existing deliveries in 0.4 development

The audit reproduced D01, D05 and D07. Serial jobs can still overwrite files, Blender can write undeclared passes and closing partial work can trigger expiry.

Use a same-directory hard link from the synced journaled stage for atomic create-only publication. On collision keep the existing file. If links are unavailable, fail delivery safely. No automatic replacement or copy-over fallback. Retain the identity-based crash recovery path. Versioned paths are the replacement workflow for this build.

Before admitting missing Blender frames, inspect the saved scene and node groups using the manager executable. Reject File Output nodes conservatively, including unused groups. This adds a scene open on replanning. Worker-side defense and qualification of linked scenes remain open.

Record explicit acceptance in a nullable jobs.accepted_at column under the existing schema 4 additive migration. Existing Finished rows have unknown consent and stay out of automatic cleanup. No wire changes. Back up stopped queues and external outputs separately. Disable automatic retention before rollback because older runtimes ignore the column and permit replacement. Drain before any switch.
