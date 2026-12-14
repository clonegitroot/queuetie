# 004 Automatic worker HTTPS

Queue operators need secure private-network workers without distributing a CA
or installing certificates on each machine. Keep worker HTTPS separate from the
local dashboard and the studio gateway. Existing sites can keep their TLS
configuration and system trust.

Use host OpenSSL to create a TLS identity in a private directory beside the
queue settings. Reuse those files on restart. The link's fragment includes a
`&sha256=` followed by the certificate's SHA-256 digest after the individual pairing
token. The worker verifies the peer certificate against that digest before
sending an HTTP request. Links without a digest use their existing transport
and normal HTTPS validation. Discovery broadcasts the endpoint only. For
nearby pairing, the operator obtains the digest through a separate trusted
channel before requesting a one-time passcode.

This avoids system-wide trust changes and keeps credentials and trust scoped to
one worker host. A changed certificate must be verified out of band and needs a
new link. An old worker launcher cannot use an automatically configured host.
A host without OpenSSL can use an existing matching certificate and key. Keep
the queue directory and its backups private, including on Windows.

The queue and worker token schema stay unchanged. Upgraded workers can still
use older links. For rollback, stop the manager and restore the previous
network settings or open the stopped queue copy. Keep the existing worker
identity files. Workers previously using shared HTTP keys need their original
configuration or a fresh link matching the restored host. Leave Windows
automatic setup and physical two-machine LAN verification open until exercised.

## 0.4 desktop discovery

Windows generates an ephemeral CNG signing key and self-signed certificate through Windows PowerShell, exporting PEM files only to the queue identity directory. No machine trust installation. Existing generated identities stay valid. Other platforms keep OpenSSL.

Opt-in discovery also answers v2 desktop queries with a sanitized computer name. The desktop uses the private response IP and port. Discovery conveys no authority. The initial TLS handshake reads the public certificate, then every request pins its full digest. Compare the ten hex characters derived from the certificate, request and workstation identity on both displays before approving. Passcodes expire with the three-minute request. Keep v1 discovery and link pairing for older launchers, custom TLS and routed networks. Turning on strict mode for an older shared-key queue requires pairing existing workers again.
