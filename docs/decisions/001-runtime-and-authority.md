# 001 Runtime and manager authority

**Status** Recommended for consolidation.

The existing Python services run the same queue on workstations and dedicated deployments. Retain the runtime, one manager per queue, and SQLite as the embedded database. Extract clearer ownership within the current process as state changes require it. A compiled rewrite has no measured advantage for the observed correctness issues. PostgreSQL, a message broker, or a separately deployed scheduler require measured contention or an explicit deployment requirement.

Evaluate SQLite WAL with concurrent polling, publication, backup and recovery tests on local manager storage. Document supported filesystems before changing journal settings. Keep shared project or output mounts separate from a live database. Keep the existing single-writer cluster recipe optional and describe it as replacement of one manager with the same volume. Stateful multi-manager promotion would require durable fencing and a separate reliability case.
