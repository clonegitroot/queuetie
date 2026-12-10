#!/usr/bin/env bash
# Run from an isolated checkout with a disposable Docker Engine 24 daemon.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# != 1 ]]; then
    echo "Usage: packaging/build-qnap-image.sh ABSOLUTE_OUTPUT_DIRECTORY" >&2
    exit 2
fi
output=$1
[[ "$output" == /* ]] || { echo "Use an absolute output directory." >&2; exit 2; }
engine=$(docker version --format '{{.Server.Version}}')
[[ "$engine" == 24.* ]] || { echo "Use Docker Engine 24 to export the Container Station archive." >&2; exit 1; }

version=$(python3 -c 'from updates import VERSION; print(VERSION)')
image="queuetie-studio:$version"
archive=queuetie-studio-qnap-amd64-legacy.tar.gz
mkdir -p "$output"
stage=$(mktemp -d "$output/.qnap-build.XXXXXX")
trap 'rm -rf "$stage"' EXIT

DOCKER_BUILDKIT=0 docker build --platform linux/amd64 -t "$image" -f deploy/qnap/Dockerfile .
docker run --rm --platform linux/amd64 --entrypoint /opt/blender/blender "$image" --version
image_id=$(docker image inspect --format '{{.Id}}' "$image")
docker save "$image" | gzip -n > "$stage/$archive"
python3 packaging/validate-qnap-image.py "$stage/$archive" "$image"
docker image rm "$image"
docker load -i "$stage/$archive"
[[ $(docker image inspect --format '{{.Id}}' "$image") == "$image_id" ]]
sed "s/^    image: queuetie-studio:.*/    image: $image/" deploy/qnap/compose.yaml > "$stage/compose.yaml"
if docker compose version >/dev/null 2>&1; then
    docker compose -f "$stage/compose.yaml" config --quiet
fi
(cd "$stage" && shasum -a 256 "$archive" compose.yaml > SHA256SUMS-QNAP.txt)
mv "$stage/$archive" "$stage/compose.yaml" "$stage/SHA256SUMS-QNAP.txt" "$output/"
