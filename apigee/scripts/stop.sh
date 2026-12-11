#!/usr/bin/env bash
# Stops and removes the Apigee Emulator container together with its anonymous
# data volume. The script is idempotent: it succeeds when the container is absent.
set -euo pipefail

# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

require_tools docker

if [[ "$(container_state)" == "absent" ]]; then
  log "Container ${APIGEE_EMULATOR_NAME} is not present. Nothing to do."
  exit 0
fi

log "Removing container ${APIGEE_EMULATOR_NAME}"
docker rm --force --volumes "${APIGEE_EMULATOR_NAME}" >/dev/null
log "Removed. The image stays in the local Docker image store."
