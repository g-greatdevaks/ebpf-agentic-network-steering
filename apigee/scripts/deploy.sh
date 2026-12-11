#!/usr/bin/env bash
# Deploys the API proxy and the test resources (API product, developer, and
# developer apps) to the running Apigee Emulator.
#
# The script is idempotent: it resets the emulator and deploys again on every
# run. The repository files are not modified. The upstream settings are applied
# to a temporary copy of the workspace.
set -euo pipefail

# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

require_tools curl python3

WORKSPACE="${APIGEE_DIR}/src/main/apigee"
TEST_BUNDLE="swarm-consumers"

[[ -d "${WORKSPACE}/environments/${APIGEE_ENVIRONMENT}" ]] \
  || die "Environment folder not found: ${WORKSPACE}/environments/${APIGEE_ENVIRONMENT}"

emulator_ready || die "The emulator does not answer on ${CONTROL_URL}. Run ./apigee/scripts/start.sh first."

STAGE="$(mktemp -d)"
trap 'rm -rf "${STAGE}"' EXIT

mkdir -p "${STAGE}/src/main"
cp -R "${WORKSPACE}" "${STAGE}/src/main/apigee"

# Apply the upstream settings and the request quota to the temporary copy.
STAGED_ENV="${STAGE}/src/main/apigee/environments/${APIGEE_ENVIRONMENT}" \
STAGED_TESTS="${STAGE}/src/main/apigee/tests/${TEST_BUNDLE}" \
UPSTREAM_HOST="${UPSTREAM_HOST}" \
UPSTREAM_PORT="${UPSTREAM_PORT}" \
UPSTREAM_HOST_HEADER="${UPSTREAM_HOST_HEADER}" \
REQUEST_QUOTA_PER_MINUTE="${REQUEST_QUOTA_PER_MINUTE}" \
python3 - <<'PYTHON'
import json
import os
import pathlib

env_dir = pathlib.Path(os.environ["STAGED_ENV"])
tests_dir = pathlib.Path(os.environ["STAGED_TESTS"])

target_servers_file = env_dir / "targetservers.json"
target_servers = json.loads(target_servers_file.read_text())
for server in target_servers:
    if server["name"] == "inference-gateway":
        server["host"] = os.environ["UPSTREAM_HOST"]
        server["port"] = int(os.environ["UPSTREAM_PORT"])
target_servers_file.write_text(json.dumps(target_servers, indent=2) + "\n")

properties_file = env_dir / "resources" / "properties" / "upstream.properties"
properties_file.write_text("host_header=" + os.environ["UPSTREAM_HOST_HEADER"] + "\n")

products_file = tests_dir / "products.json"
products = json.loads(products_file.read_text())
for product in products:
    product["quota"] = str(int(os.environ["REQUEST_QUOTA_PER_MINUTE"]))
    product["quotaInterval"] = "1"
    product["quotaTimeUnit"] = "minute"
products_file.write_text(json.dumps(products, indent=2) + "\n")
PYTHON

# The workspace archive keeps the src/main/apigee layout of an Apigee workspace.
# The test resources are sent as a separate archive.
(
  cd "${STAGE}"
  python3 -m zipfile -c workspace.zip \
    src/main/apigee/apiproxies \
    src/main/apigee/environments
)
(
  cd "${STAGE}/src/main/apigee/tests/${TEST_BUNDLE}"
  python3 -m zipfile -c "${STAGE}/tests.zip" products.json developers.json developerapps.json
)

# Sends a POST request to the control port and fails on an unexpected status code.
control_post() {
  local description="$1" expected="$2" path="$3" file="${4:-}"
  local args=(-sS -m 120 -o "${STAGE}/response.txt" -w '%{http_code}' -X POST)
  if [[ -n "${file}" ]]; then
    args+=(-H 'Content-Type: application/octet-stream' --data-binary "@${file}")
  fi
  local code
  code="$(curl "${args[@]}" "${CONTROL_URL}${path}")"
  if [[ "${code}" != "${expected}" ]]; then
    cat "${STAGE}/response.txt" >&2 || true
    die "${description} failed with HTTP ${code}."
  fi
  local body
  body="$(tr -d '\n' < "${STAGE}/response.txt")"
  log "${description}: HTTP ${code}${body:+ ${body}}"
}

control_post "Reset the emulator" 201 "/v1/emulator/reset"
control_post "Deploy environment '${APIGEE_ENVIRONMENT}'" 200 "/v1/emulator/deploy?environment=${APIGEE_ENVIRONMENT}" "${STAGE}/workspace.zip"
control_post "Export test resources '${TEST_BUNDLE}'" 200 "/v1/emulator/setup/tests" "${STAGE}/tests.zip"

log "Deployed API proxies: $(curl -sS -m 10 "${CONTROL_URL}/v1/emulator/tree" | tr -d ' \n')"
log "Upstream: http://${UPSTREAM_HOST}:${UPSTREAM_PORT} with Host header ${UPSTREAM_HOST_HEADER}"
log "Request quota of the API product: ${REQUEST_QUOTA_PER_MINUTE} per minute per consumer app"
log "API proxy base URL: ${TRAFFIC_URL}/v1"
log "Next step: ./apigee/scripts/demo.sh"
