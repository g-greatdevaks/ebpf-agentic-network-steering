#!/usr/bin/env bash
# Preflight checks for host prerequisites.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

REQUIRED_CMDS=(docker kind kubectl helm python3 curl)
for cmd in "${REQUIRED_CMDS[@]}"; do
  command -v "${cmd}" >/dev/null 2>&1 || die "Required command not found: ${cmd}"
done

docker info >/dev/null 2>&1 || die "Docker daemon is not reachable."

log "Preflight checks passed (docker, kind, kubectl, helm, python3, curl available)."
