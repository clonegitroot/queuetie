# Architecture decision records

| Record | Status | Decision |
| --- | --- | --- |
| [001 Runtime and manager authority](001-runtime-and-authority.md) | Recommended for consolidation | Keep Python and SQLite, with a single authoritative manager. |
| [002 Execution and publication](002-execution-and-publication.md) | Proposed for reliability milestones | Persist attempts and fence output at publication. |
| [003 Compatibility, storage, and integration](003-compatibility-storage-integration.md) | Proposed for staged delivery | Keep legacy entry points while evolving versioned interfaces. |

Revisit proposed decisions using the corresponding milestone evidence. Record any superseding decision and its compatibility impact.
