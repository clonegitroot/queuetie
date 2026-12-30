# Manager startup and submission regression audit

Scope: repeated Windows startup, dashboard loss, and Blender submission from the
Mac worker and Windows host on 0.6.6. Existing production queues were read only.

| Finding | Evidence | Candidate correction |
| --- | --- | --- |
| Worker-list GET mutates notification state and fails under a held SQLite writer | Supplied Windows traceback; released-code regression times out | Read-only GET, one background presence sampler, no unchanged writes |
| Busy health is treated as absence, allowing competing launch attempts | Supplied supervisor-lock traceback and HTTP-503 logs; two real supervisor processes | Per-port Windows instance gate/reopen event; recognize liveness; bounded lock wait |
| Add-on submission waits on cleanup inventory before uploading | Add-on source, no upload POST in supplied log, measured fast summary versus slow full settings; blocked-inventory fixture | Fast settings on host and summary request in add-on |
| Cleanup holds writer and upload locks while scanning files | Direct source review and blocked-inventory regression | Read-only scan, data-version fence before batched unlink, preserve identity/pin checks |
| Preflight timeouts falsely suggest an interrupted upload | No POST in log; operator fixture | Track whether upload started; preserve unknown-result warning only after POST |

Confirmed limits: a version match proves the local component responds; it does
not prove the selected host can accept a scene. The precise production writer
that caused earlier locks is not established by the logs. Automatic inventory
still runs in the scheduler loop and can delay dispatch while scanning slow
storage; moving maintenance off that loop needs separate lifecycle/queue-switch
ownership checks. This candidate fixes request availability and writer/admission
contention without introducing an unowned cleanup thread.

Validation uses generated scenes, disposable queues, controlled failures and
file-byte/timestamp comparisons. See Progress and decisions 017/018 for migration
and remaining native affected-machine acceptance. No queue reset or re-pairing.
