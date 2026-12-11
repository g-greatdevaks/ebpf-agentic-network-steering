#!/usr/bin/env bash
# Interactive live demo: pins heavy context/queue load onto vllm-sim-0, then fires
# identical multi-agent swarm bursts through Static Round-Robin vs. Dynamic EPP Steering.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

python3 "${REPO_ROOT}/demo/bench/bench_steering.py" \
  --mode live-demo \
  --context "${KUBE_CONTEXT}" \
  --namespace "${SWARM_NS}" \
  --gateway-url "http://127.0.0.1:${GATEWAY_HOST_PORT}"
