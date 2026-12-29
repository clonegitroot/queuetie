# Build and release guide

1. Confirm the repository, intended ref, version and release channel. Keep a private repository private until its owner authorizes the visibility change. Compare the release candidate with the previous tag and describe verification limits accurately.
2. Keep the manager version in `updates.py`, the Blender extension manifest, and the Mac bundle version in sync. Update README downloads, the user guide and relevant troubleshooting or operator instructions. Use screenshots from the actual application with fictional data, and reuse the bundled app icon.
3. Run `python3 tests/test_asset_paths.py -v` and `python3 tests/test_farm.py -v`. Exercise real Blender for shared assets and changed render paths. Test native launcher or deployment changes on the affected platforms before claiming support for those paths.
4. Build using `packaging/build-release.sh` on macOS with Xcode and Python 3.11+. Inspect the platform archives and verify the Mac signature. Run `packaging/build-release.sh --installers` with `MAKENSIS` available for the Windows setup EXE, macOS DMG, and Debian package. For a release, download the native `queuetie.exe` artifact from the Windows validation job for the exact source commit and set `QUEUETIE_WINDOWS_APP` to its path before packaging. Verify each installer separately before adding it to a release. Generate a SHA-256 manifest for the Mac ZIP, Windows suite ZIP, Linux tarball, Windows worker ZIP, and standalone Blender extension. Keep contact details, queue data, customer scenes, and credentials out of release artifacts.
5. Push approved source changes to GitHub. Attach the packages and checksum manifest to a GitHub Release targeting the verified source commit. Mark validation builds as prereleases. The in-app update check follows stable releases. Verify the uploaded files by downloading and comparing hashes.
6. Run the github-to-vibes workflow with that release’s approved README and media. Back up the live WordPress site before changes. Update English and German content in place and verify Vibes visibility. Use public-safe project copy while downloads require GitHub access.


## Stable release command

From the reviewed Git checkout, push the source branch once so **Validate**
runs for the candidate commit. On macOS, use the same private state directory
and release notes for both commands:

```sh
packaging/release-stable.sh prepare HEAD /path/to/release-state /path/to/notes.md
packaging/release-stable.sh publish HEAD /path/to/release-state /path/to/notes.md
```

The first command validates synchronized versions, downloads the exact
commit’s Windows launcher and tested installer from CI, builds the other
packages once, and records their checksums. Rehearse the updater with the
prepared runtime before publishing. The second command reuses the same
verified files, uploads missing draft assets, downloads them for checksum
verification, and then marks the release stable. Rerunning it after an
interruption reuses the completed build and partial upload. Verify the live
updater and refresh both Vibes locales separately.

## Online manager runtime updates

For the first stable release containing the Windows updater file replacement
fix, tell users who see **The manager update folder is unavailable** to back
up their stopped queue and run the fixed Windows Setup once. They can then
reopen their existing queue and use the online updater for later releases.

Generate `queuetie-studio-update.zip` in the isolated release checkout with
`python3 packaging/package-studio-update.py`. Include it in the checksums and
publish it as a stable release asset only after verifying the upgrade and
rollback using disposable queues and the affected supervisors. The updater uses GitHub's release
asset SHA-256 digest, so verify that the uploaded asset has a digest before
announcing the in-app update. Keep patch notes in the GitHub release body.

Publish a replacement image for changes to the queue schema, supervisor,
Blender binary, Caddy, or base OS. The manager-only update archive is for
releases compatible with the image's existing supervisor and queue schema.
Run the **Build QNAP image candidate** workflow at the release ref, or run
`packaging/build-qnap-image.sh` from an isolated checkout against a disposable
Docker Engine 24 daemon. Attach the classic archive, matching Compose file,
and `SHA256SUMS-QNAP.txt` only after the [QNAP smoke test](TESTING.md#verify-the-qnap-image-and-studio-updater).
Record the exact archive checksum, QTS model/version and Container Station
version. A successful load on Docker alone does not establish QTS compatibility.

## Native and downloaded runtime baselines

Online packages must include the canonical native runtime files without source
rewriting. Run the frozen native 0.6.5 validator against the exact final archive,
in addition to the current validator and supervisor upgrade/rollback checks.
`tests/test_studio_update.py` covers the old native reader and both complete
layouts; `tests/test_desktop_update.py` starts from native source rather than
extracting its starting installation from the candidate ZIP.

Older embedded-only update readers require a one-time installer upgrade to the
dual-layout validator. Schema changes remain a separate manual-upgrade boundary;
never bypass a manifest/schema or digest failure to make a package install.
