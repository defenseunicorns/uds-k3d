#!/usr/bin/env bash
# Copyright 2026 Defense Unicorns
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Defense-Unicorns-Commercial

set -euo pipefail

cd "$(dirname "$0")/.."
mode=${1:-build}
arch=${2:-${UDS_ARCH:-$(uname -m)}}
case "$arch" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
esac
image_name=${3:-ghcr.io/defenseunicorns/uds-k3d/k3s}
image_tag=v1.37.2-k3s1-kine1
case "$mode" in
  build) architectures=("$arch"); output=(--load) ;;
  publish) architectures=(amd64 arm64); output=(--push) ;;
  *) echo 'Usage: build-k3s-compaction-image.sh build|publish [amd64|arm64] [image-name]' >&2; exit 1 ;;
esac
for architecture in "${architectures[@]}"; do
  case "$architecture" in
    amd64|arm64) ;;
    *) echo "Unsupported architecture: $architecture" >&2; exit 1 ;;
  esac
done

if [[ "$mode" == publish ]]; then
  if manifest=$(docker buildx imagetools inspect "$image_name:$image_tag" 2>&1); then
    echo "Skipping $image_name:$image_tag: already published"
    exit 0
  fi
  case "$manifest" in
    "ERROR: $image_name:$image_tag: not found") ;;
    *) printf '%s\n' "$manifest" >&2; exit 1 ;;
  esac
fi

build_dir="$(pwd)/build/k3s-compaction"
source_dir="$build_dir/source"
mkdir -p "$build_dir/runtime/build/out"
if [[ ! -d "$source_dir" ]]; then
  git clone --depth 1 --branch v1.37.2+k3s1 https://github.com/k3s-io/k3s.git "$source_dir"
fi
python3 scripts/prepare-k3s-compaction.py "$source_dir"

platforms=()
for architecture in "${architectures[@]}"; do
  platforms+=("linux/$architecture")
  # Use upstream's full build and packaging, rather than replacing only the
  # outer CLI and accidentally retaining the unpatched embedded server binary.
  docker buildx build --platform "linux/$architecture" \
    --build-arg GIT_TAG=v1.37.2+k3s1 \
    --build-arg COMMIT=f6973cb850e9b245585363d15bde80904ac862fd \
    --build-arg TREE_STATE=dirty --build-arg DIRTY=-kine1 \
    --file "$source_dir/Dockerfile.compaction" --target result \
    --output "type=local,dest=$build_dir/$architecture" "$source_dir"
  cp "$build_dir/$architecture/build/out/data-linux-$architecture.tar.zst" "$build_dir/runtime/build/out/"
done
platform_list=$(IFS=,; echo "${platforms[*]}")
docker buildx build --platform "$platform_list" \
  --build-arg TAG=v1.37.2+k3s1 \
  --file "$source_dir/Dockerfile.compaction-runtime" \
  --tag "$image_name:$image_tag" "${output[@]}" "$build_dir/runtime"
