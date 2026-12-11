#!/usr/bin/env bash
# Starts the Apigee Emulator container and waits until it is ready.
# The script is idempotent: a running container is left as it is.
set -euo pipefail

# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

require_tools docker curl

case "$(container_state)" in
  running)
    log "Container ${APIGEE_EMULATOR_NAME} is already running."
    ;;
  absent)
    log "Starting ${APIGEE_EMULATOR_NAME} from ${APIGEE_EMULATOR_IMAGE}"
    # Both ports are bound to 127.0.0.1, so the emulator is not reachable from
    # other machines. The host-gateway entry lets the API proxy reach the
    # gateway port that the kind cluster publishes on the workstation.
    docker run --detach \
      --name "${APIGEE_EMULATOR_NAME}" \
      --publish "127.0.0.1:${APIGEE_CONTROL_PORT}:8080" \
      --publish "127.0.0.1:${APIGEE_TRAFFIC_PORT}:8998" \
      --add-host "host.docker.internal:host-gateway" \
      "${APIGEE_EMULATOR_IMAGE}" >/dev/null
    ;;
  *)
    log "Container ${APIGEE_EMULATOR_NAME} exists but is not running. Starting it."
    docker start "${APIGEE_EMULATOR_NAME}" >/dev/null
    ;;
esac

log "Waiting for the emulator (the first start takes about 40 seconds)..."
wait_for_emulator 240

log "Emulator is ready."
log "  Control port: ${CONTROL_URL}"
log "  Traffic port: ${TRAFFIC_URL}"
log "Next step: ./apigee/scripts/deploy.sh"
