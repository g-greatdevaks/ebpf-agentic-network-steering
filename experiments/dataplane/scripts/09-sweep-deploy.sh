#!/usr/bin/env bash
# Follow-up sweep: deploy the workload into dp-sweep (fortio server/client, streaming
# server/client). Idempotent. Images that only exist in the local image store are copied
# into the kind node first.
set -euo pipefail

export DP_CILIUM_CLUSTER="${DP_CILIUM_CLUSTER:-dp-sweep}"
# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

dp=cilium
STREAM_IMAGE="${STREAM_IMAGE:-python:3.12-slim}"
AGENT_IMAGE="${AGENT_IMAGE:-edge-dlp-agent:0.13}"

for image in "${STREAM_IMAGE}" "${AGENT_IMAGE}"; do
  if ! node_exec "${dp}" crictl images 2>/dev/null | grep -q "${image%%:*}"; then
    docker image inspect "${image}" >/dev/null 2>&1 || die "Image ${image} is not in the local image store."
    kind load docker-image "${image}" --name "$(cluster_name "${dp}")" >/dev/null
  fi
done

kctl "${dp}" wait --for=condition=Ready node --all --timeout=180s >/dev/null
kctl "${dp}" create namespace "${BENCH_NS}" --dry-run=client -o yaml | kctl "${dp}" apply -f - >/dev/null
kctl "${dp}" -n "${BENCH_NS}" create configmap stream-tool \
  --from-file=stream.py="${DP_DIR}/tools/stream.py" --dry-run=client -o yaml |
  kctl "${dp}" apply -f - >/dev/null
kctl "${dp}" apply -f "${DP_DIR}/manifests/sweep-workload.yaml" >/dev/null
kctl "${dp}" -n "${BENCH_NS}" wait --for=condition=Ready \
  pod/fortio-server pod/fortio-client pod/stream-server pod/stream-client --timeout=240s >/dev/null

svc="$(service_ip "${dp}")"
kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
  fortio curl -quiet "http://${svc}:8080/echo?size=16" >/dev/null 2>&1 ||
  die "fortio Service ${svc}:8080 does not answer."
log "Workload ready in $(cluster_name "${dp}") (fortio Service ${svc})."
