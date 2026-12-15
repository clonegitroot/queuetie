#!/bin/bash
# Prepare or publish a stable release from a validated, committed source revision.
set -euo pipefail

if [[ $# != 4 || ( "$1" != prepare && "$1" != publish ) ]]; then
    echo "Usage: $0 prepare|publish COMMIT STATE_DIRECTORY RELEASE_NOTES_FILE" >&2
    exit 2
fi

stage="$1"
source_root="$(git rev-parse --show-toplevel)"
commit="$(git rev-parse --verify "$2^{commit}")"
repository="clonegitroot/queuetie"
mkdir -p "$3"
state="$(cd "$3" && pwd)"
notes="$(cd "$(dirname "$4")" && pwd)/$(basename "$4")"
case "$state/" in
    "$source_root/"*) echo "Use a state directory outside the source checkout." >&2; exit 2 ;;
esac
test -s "$notes"
bundle="$state/$commit"
mkdir -p "$bundle"
cd "$bundle"

# Only completed, checksum-verified builds are reused.
if [[ ! -s SHA256SUMS.txt ]]; then
    git -C "$source_root" archive "$commit" | tar -xf -
    version="$(python3 -c 'import tomllib; print(tomllib.load(open("addon/blender_manifest.toml", "rb"))["version"])')"
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
    grep -Fxq "VERSION = \"$version\"" updates.py
    [[ "$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' packaging/macos/Info.plist)" == "$version" ]]

    run="$(gh run list --repo "$repository" --workflow validate.yml --commit "$commit" \
        --status success --limit 1 --json databaseId --jq '.[0].databaseId // empty')"
    if [[ -z "$run" ]]; then
        echo "Successful Validate run required for $commit." >&2
        exit 1
    fi
    mkdir -p windows-desktop windows-installer
    if [[ ! -s windows-desktop/queuetie.exe ]]; then
        gh run download "$run" --repo "$repository" --name windows-desktop --dir windows-desktop
    fi
    if [[ ! -s windows-installer/queuetie-setup.exe ]]; then
        gh run download "$run" --repo "$repository" --name windows-validated-installer --dir windows-installer
    fi
    test -s windows-desktop/queuetie.exe
    test -s windows-installer/queuetie-setup.exe
    printf '%s\n' "$version" > release-version
    QUEUETIE_WINDOWS_APP="$bundle/windows-desktop/queuetie.exe" MAKENSIS= packaging/build-release.sh --installers
    cp windows-installer/queuetie-setup.exe queuetie-windows-setup.exe
    python3 packaging/package-studio-update.py
    hdiutil verify queuetie-macos.dmg
    for archive in "queuetie-$version.zip" queuetie-{macos,windows,windows-worker,studio-update}.zip; do
        unzip -tq "$archive"
    done
    tar -tzf queuetie-linux.tar.gz >/dev/null
    ar -t queuetie-linux.deb >/dev/null
    shasum -a 256 "queuetie-$version.zip" \
        queuetie-linux.{deb,tar.gz} queuetie-macos.{dmg,zip} \
        queuetie-studio-update.zip queuetie-windows-setup.exe \
        queuetie-windows-worker.zip queuetie-windows.zip > SHA256SUMS.pending
    mv SHA256SUMS.pending SHA256SUMS.txt
fi

shasum -a 256 -c SHA256SUMS.txt
version="$(cat release-version)"
tag="v$version"
if [[ "$stage" == prepare ]]; then
    echo "Verified release candidate: $bundle"
    exit 0
fi

# An existing tag must resolve to the exact candidate. Keep a draft until every
# asset has been uploaded and downloaded successfully.
remote_tag="$(git -C "$source_root" ls-remote --refs "https://github.com/$repository.git" "refs/tags/$tag" | cut -f1)"
if [[ -z "$remote_tag" ]]; then
    gh api "repos/$repository/git/refs" -f ref="refs/tags/$tag" -f sha="$commit" >/dev/null
elif [[ "$remote_tag" != "$commit" ]]; then
    echo "Tag $tag points to $remote_tag, expected $commit." >&2
    exit 1
fi

if ! gh release view "$tag" --repo "$repository" >/dev/null 2>&1; then
    gh release create "$tag" --repo "$repository" --verify-tag --draft --title "queuetie $version" --notes-file "$notes"
fi
draft="$(gh release view "$tag" --repo "$repository" --json isDraft --jq .isDraft)"
assets="$(gh release view "$tag" --repo "$repository" --json assets --jq '.assets[].name')"
while read -r checksum file; do
    if ! grep -Fxq "$file" <<<"$assets"; then
        [[ "$draft" == true ]] || { echo "Published release lacks $file." >&2; exit 1; }
        gh release upload "$tag" "$file" --repo "$repository"
    fi
done < <(cat SHA256SUMS.txt; printf '%s  SHA256SUMS.txt\n' manifest)

remote="$(mktemp -d "$bundle/verify.XXXXXX")"
trap 'rm -rf "$remote"' EXIT
gh release download "$tag" --repo "$repository" --pattern 'queuetie-*' --pattern SHA256SUMS.txt --dir "$remote"
cmp SHA256SUMS.txt "$remote/SHA256SUMS.txt"
(cd "$remote" && shasum -a 256 -c SHA256SUMS.txt)
if [[ "$draft" == true ]]; then
    gh release edit "$tag" --repo "$repository" --draft=false --latest
fi
gh release view "$tag" --repo "$repository" --json url --jq .url
