# 013 Resilient queue connections

Status: implemented candidate; physical network and platform acceptance open.

## Decision

Separate the persisted queue UUID from its current service addresses. Reuse
`notification_identity.queue`, the workstation UUID and standalone `worker-id`.
Keep certificate pins and revocable credentials as the trust and authorization
boundary. Neither a UUID, computer name, IP nor MAC address grants access.

Reuse the standard-library worker transport and UDP discovery service. A new
`queuetie-recover-v1` query carries a fresh nonce and returns only a worker port.
The client uses the datagram source IP, verifies its existing certificate pin
before sending a credential, and reads authenticated `GET /connection` metadata.
The version 1 descriptor contains the queue UUID, a process instance UUID and an
optional secure team port. The instance UUID distinguishes simultaneous restored
copies while treating multiple interfaces of one process as alternate routes.
Conflicting verified instances stop automatic selection.

Recovery discovery is independent of permission to pair new computers. An
existing automatically configured HTTPS host restores its listener when paired
worker records exist, even if nearby pairing is disabled. Original v1/v2 queries
retain their wire format and only answer when nearby pairing is enabled.
`QUEUETIE_RECOVERY=0` opts a process out of automatic recovery; it does not revoke
existing credentials or remove the secure team listener used by migrated clients.

The host periodically refreshes eligible private IPv4 interface bindings. New
sockets share the same broker, grants and authorizer; old accept sockets retire
after a replacement is available. Explicit worker binds and launch-managed
advertised hosts remain authoritative. Automatically generated IP advertisements
use the live interface rather than the original setup IP. No wildcard listener
is introduced unless the operator already selected one. Local admin stays on
loopback. An unavailable network at startup is retried.

## Migration

Legacy desktop team records can contain an HTTP team URL and a pinned HTTPS
worker link. The existing worker pin can authenticate a new address even when
the old IP is already unreachable. Read its descriptor, independently validate
the existing team session on pinned HTTPS `GET /team/connection`, then atomically
save both endpoints and the queue UUID. Retain the local connection ID, name,
worker identity, credentials, pause settings and all other saved queues.

The secure team listener reuses the existing host certificate and member store.
Its port is retained in the additive `team_recovery_settings` SQLite table. The
legacy team listener stays available for old clients. Transport security does
not expand a member's role or let a worker token authorize dashboard operations.

Workstation entries add `connection_version: 1` and `queue_id` while retaining
`link` and `queue` aliases. Standalone workers retain `pairing.txt` and `worker-id`;
`connection.json` holds non-secret UUID/pin metadata. Each file uses atomic
replacement. The pairing link remains the credential source if metadata and link
updates are interrupted. The CLI uses the same in-process resolver without
changing its command line contract.

An upgraded client preserves an old host's original route after a pinned 404
on the descriptor. It retries discovery after address failure and learns the
descriptor after the host upgrade. A supported host/client upgrade in either
order therefore converges without new pairing. Unpinned HTTP records are kept
intact and require guided secure pairing to gain relocation. Custom HTTPS keeps
normal CA/hostname validation; it does not silently substitute IPs or disable
hostname checks. Original direct-address clients retain their original behavior.

## Retry and rendering rules

Use one resolver for worker requests and Workstation routing. Discovery and
candidate checks are bounded, shared by concurrent requests and throttled with
backoff and jitter. A failed operation is not replayed by the resolver. In
particular, submissions and mutations with an unknown result remain errors;
existing worker receipt/lease retry rules decide whether transfer may resume.
Recovery never renews an expired grant, reassigns frames or changes the scheduler.

The Workers panel keeps the selected queue, shows reconnecting status, offers
Retry connection and places the saved address and recovery reason in details.
Diagnostics never expose invitation links, sessions or worker credentials.

## Rollback and limits

No job schema, frame format or worker assignment protocol changes. Stop the
process and take a complete private queue/settings backup before an upgrade.
Older code ignores the additive table and fields, but a migrated HTTPS team
route may be unavailable on an older host. Restore the stopped pre-upgrade
workstation settings along with the compatible host backup, or use its original
legacy endpoint; preserve all certificate and worker identity files. External
published outputs need their usual separate backup.

Recovery needs a reachable private IPv4 LAN, allowed UDP discovery, and the
original pairing identity. It cannot traverse isolated guest Wi-Fi or create a
route through arbitrary VPNs/routers. Manual DNS routes remain usable. Browser
cookies/bookmarks tied to an old remote origin do not migrate automatically;
joined local desktop workstations do. IPv6-only discovery, a cloud rendezvous
service and an independent-clone identity reset workflow are separate work.

See Testing's resilient connection checks and Progress for measured evidence.
The 30-second reconnect target and native Windows/Linux interface behavior
remain acceptance gates until exercised on physical networks.
