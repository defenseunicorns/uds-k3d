# Copyright 2026 Defense Unicorns
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Defense-Unicorns-Commercial

"""Prepare the pinned upstream K3s build with the Kine compaction backport."""

from pathlib import Path
import shutil
import subprocess
import sys

K3S_COMMIT = "f6973cb850e9b245585363d15bde80904ac862fd"
ROOT = Path(__file__).resolve().parent.parent


def prepare(source):
    commit = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if commit != K3S_COMMIT:
        raise ValueError(f"Expected K3s {K3S_COMMIT}, got {commit}")
    subprocess.run(["git", "-C", str(source), "diff", "--exit-code", "HEAD", "--"], check=True)
    dockerfile = (source / "Dockerfile").read_text()
    marker = "COPY ./go.mod ./go.sum ./main.go ./\n"
    if dockerfile.count(marker) != 1:
        raise ValueError("Upstream K3s Dockerfile changed; reassess the backport")
    # The patched module and replace directive are inherited by the upstream
    # manifests/build stages. Test the same source that K3s will compile.
    patch_stage = r'''COPY ./uds-kine-compaction.patch ./uds-kine-compaction.patch
RUN --mount=type=cache,id=gomod,target=/go/pkg/mod \
    test "$(go list -m -f '{{.Version}}' github.com/k3s-io/kine)" = v0.17.1 && \
    go mod download github.com/k3s-io/kine && \
    cp -a "$(go env GOMODCACHE)/github.com/k3s-io/kine@v0.17.1" ./patched-kine && \
    chmod -R u+w ./patched-kine && \
    patch -d patched-kine -p1 < uds-kine-compaction.patch && \
    go mod edit -replace=github.com/k3s-io/kine=./patched-kine
RUN --mount=type=cache,id=gomod,target=/go/pkg/mod \
    --mount=type=cache,id=kine-compaction-tests,target=/root/.cache/go-build \
    cd patched-kine && CGO_ENABLED=1 go test -mod=readonly -p 2 ./pkg/logstructured/...
'''
    (source / "Dockerfile.compaction").write_text(dockerfile.replace(marker, marker + patch_stage))
    shutil.copyfile(ROOT / "docker/k3s-compaction/kine-compaction.patch", source / "uds-kine-compaction.patch")

    # Preserve upstream runtime packaging (including all embedded runtime tools),
    # then apply this repository's existing glibc/OpenSSL compatibility layer.
    custom = (ROOT / "docker/Dockerfile").read_text()
    wolfi = custom.split("ARG WOLFI_IMAGE=", 1)[1].split("\n", 1)[0]
    compatibility = custom.split("FROM rancher/k3s:${K3S_TAG}\n", 1)[1]
    runtime = f"ARG WOLFI_IMAGE={wolfi}\nFROM ${{WOLFI_IMAGE}} AS wolfi\n"
    runtime += (source / "package/Dockerfile").read_text() + "\n" + compatibility
    runtime += f'\nLABEL io.defenseunicorns.kine.compaction-fix="1" io.defenseunicorns.k3s.source="{K3S_COMMIT}"\n'
    (source / "Dockerfile.compaction-runtime").write_text(runtime)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve())
