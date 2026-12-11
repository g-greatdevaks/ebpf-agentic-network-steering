#!/usr/bin/env bash
# Shared settings and helpers for the Apigee Emulator demo.
# This file is sourced by start.sh, deploy.sh, demo.sh, and stop.sh.
# Every setting can be overridden through an environment variable of the same name.

APIGEE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Apigee Emulator image, pinned by tag and by digest.
APIGEE_EMULATOR_IMAGE="${APIGEE_EMULATOR_IMAGE:-gcr.io/apigee-release/hybrid/apigee-emulator:2.0.4@sha256:42bbf1f1f66e78d0afb97e8eb0cbb4966053f2ea1a62bc0758bcb5766bc36993}"
APIGEE_EMULATOR_NAME="${APIGEE_EMULATOR_NAME:-apigee-emulator-onesummit}"

# Both ports are published on the loopback interface only.
# Control port: deployment interface of the emulator (8080 inside the container).
# Traffic port: API proxy traffic (8998 inside the container).
APIGEE_CONTROL_PORT="${APIGEE_CONTROL_PORT:-19080}"
APIGEE_TRAFFIC_PORT="${APIGEE_TRAFFIC_PORT:-19998}"

# Name of the Apigee environment folder under src/main/apigee/environments.
APIGEE_ENVIRONMENT="${APIGEE_ENVIRONMENT:-local}"

# Upstream of the API proxy: the shared Envoy gateway of the lab, as seen from
# inside the emulator container, and the Host header that selects the HTTPRoute.
UPSTREAM_HOST="${UPSTREAM_HOST:-host.docker.internal}"
UPSTREAM_PORT="${UPSTREAM_PORT:-18080}"
UPSTREAM_HOST_HEADER="${UPSTREAM_HOST_HEADER:-steered.swarm.local}"

# Request quota of the API product, per consumer app and per minute.
REQUEST_QUOTA_PER_MINUTE="${REQUEST_QUOTA_PER_MINUTE:-30}"

CONTROL_URL="http://127.0.0.1:${APIGEE_CONTROL_PORT}"
TRAFFIC_URL="http://127.0.0.1:${APIGEE_TRAFFIC_PORT}"

log() {
  printf '[apigee] %s\n' "$*" >&2
}

die() {
  printf '[apigee] ERROR: %s\n' "$*" >&2
  exit 1
}

require_tools() {
  local tool
  for tool in "$@"; do
    command -v "${tool}" >/dev/null 2>&1 || die "Required tool not found: ${tool}"
  done
}

# Prints the state of the emulator container: running, exited, created, ..., or absent.
container_state() {
  local state
  if state="$(docker inspect --format '{{.State.Status}}' "${APIGEE_EMULATOR_NAME}" 2>/dev/null)" \
    && [[ -n "${state}" ]]; then
    printf '%s\n' "${state}"
  else
    printf 'absent\n'
  fi
}

# Succeeds when the control port of the emulator answers.
emulator_ready() {
  local code
  code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' "${CONTROL_URL}/v1/emulator/version" || true)"
  [[ "${code}" == "200" ]]
}

# Waits until the control port of the emulator answers, or fails after the given number of seconds.
wait_for_emulator() {
  local timeout_seconds="${1:-240}"
  local waited=0
  until emulator_ready; do
    if [[ "$(container_state)" != "running" ]]; then
      die "Container ${APIGEE_EMULATOR_NAME} stopped while starting. Inspect it with: docker logs ${APIGEE_EMULATOR_NAME}"
    fi
    if (( waited >= timeout_seconds )); then
      die "The emulator did not become ready within ${timeout_seconds} seconds."
    fi
    sleep 3
    waited=$(( waited + 3 ))
  done
}
