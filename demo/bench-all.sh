#!/usr/bin/env bash
# Run the 3-round interleaved benchmark and render an HTML report for that run.
#
# Usage: ./demo/bench-all.sh [OUT_DIR]
#
# OUT_DIR defaults to results/runs/<UTC timestamp>, which git ignores, and the
# report is written to OUT_DIR/report.html. The committed dataset and report
# (results/baseline and results/report.html) change only when OUT_DIR is
# results/baseline. README.md and the slides quote the committed dataset, so
# both need a rebuild after the baseline is regenerated.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="${1:-${REPO_ROOT}/results/runs/${STAMP}}"
mkdir -p "${OUT_DIR}"
OUT_DIR="$(cd "${OUT_DIR}" && pwd)"

if [[ "${OUT_DIR}" == "${REPO_ROOT}/results/baseline" ]]; then
  REPORT_OUT="${REPO_ROOT}/results/report.html"
else
  REPORT_OUT="${OUT_DIR}/report.html"
fi

log "Running 3-round interleaved multi-agent steering benchmark -> ${OUT_DIR}"
python3 "${REPO_ROOT}/demo/bench/bench_steering.py" \
  --mode benchmark \
  --rounds 3 \
  --context "${KUBE_CONTEXT}" \
  --namespace "${SWARM_NS}" \
  --sidecar-namespace "${SIDECAR_COMPARE_NS}" \
  --gateway-url "http://127.0.0.1:${GATEWAY_HOST_PORT}" \
  --out-dir "${OUT_DIR}"

log "Rendering HTML report -> ${REPORT_OUT}"
python3 "${REPO_ROOT}/demo/report.py" --in "${OUT_DIR}" --out "${REPORT_OUT}"

log "Benchmark complete. Raw data: ${OUT_DIR}  Report: ${REPORT_OUT}"
