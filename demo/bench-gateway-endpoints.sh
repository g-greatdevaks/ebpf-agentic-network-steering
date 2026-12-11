#!/usr/bin/env bash
# Benchmark three L7 API endpoints (/catalog, /catalog/product?productId=42,
# /catalog/menu/items) through the full sidecarless path:
#   Pod (catalog-bench-client) -> ClusterIP Service agent-gateway-istio
#   (Cilium eBPF socketLB) -> Shared Envoy Gateway (HTTPRoute path routing)
#   -> three distinct backend Services/Pods.
#
# Tests sequential and parallel concurrency (1, 8, 64) with keep-alive enabled
# and disabled, plus a simultaneous mixed parallel burst hitting all three
# endpoints at once. Cleans up its temporary resources on exit unless KEEP=1.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

OUT_DIR="${1:-${REPO_ROOT}/results/runs/gateway-endpoints-$(date -u +%Y%m%dT%H%M%SZ)}"
REPS="${REPS:-2}"
DURATION="${DURATION:-5s}"
WARMUP="${WARMUP:-1s}"
CONCURRENCIES="${CONCURRENCIES:-1 8 64}"
KEEP="${KEEP:-0}"
MANIFEST="${REPO_ROOT}/manifests/gateway-endpoints/catalog-endpoints.yaml"

mkdir -p "${OUT_DIR}/raw"

cleanup() {
  if [[ "${KEEP}" != "1" ]]; then
    log "Cleaning up temporary catalog benchmark resources..."
    kctl delete -f "${MANIFEST}" --ignore-not-found=true >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

log "Deploying three-endpoint catalog workloads and HTTPRoute on ${CLUSTER_NAME}..."
kctl apply -f "${MANIFEST}" >/dev/null
for dep in catalog-root catalog-product catalog-menu catalog-bench-client; do
  kctl -n agent-swarm rollout status "deployment/${dep}" --timeout=120s >/dev/null
done

CLIENT_POD="$(kctl -n agent-swarm get pod -l app=catalog-bench-client -o jsonpath='{.items[0].metadata.name}')"
GW_SVC_IP="$(kctl -n agent-swarm get svc agent-gateway-istio -o jsonpath='{.spec.clusterIP}')"
GW_POD_IP="$(kctl -n agent-swarm get pod -l gateway.networking.k8s.io/gateway-name=agent-gateway -o jsonpath='{.items[0].status.podIP}')"
GW_URL="http://${GW_SVC_IP}"

log "Client Pod: ${CLIENT_POD} | Gateway ClusterIP: ${GW_SVC_IP} -> Pod IP: ${GW_POD_IP}"

# Record pod placement and verify L7 path routing to each distinct backend.
{
  echo "cluster=${CLUSTER_NAME}"
  echo "timestamp_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "gateway_cluster_ip=${GW_SVC_IP}"
  echo "gateway_pod_ip=${GW_POD_IP}"
  echo ""
  echo "=== Pods ==="
  kctl -n agent-swarm get pods -l app.kubernetes.io/component=catalog-bench -o wide
  echo ""
  echo "=== HTTPRoute ==="
  kctl -n agent-swarm get httproute catalog-endpoints-route -o yaml
} > "${OUT_DIR}/topology.txt"

log "Verifying L7 path routing for all three endpoints through Envoy Gateway..."
{
  for path in "/catalog" "/catalog/product?productId=42" "/catalog/menu/items"; do
    echo ">>> GET ${path} (Host: catalog.swarm.local)"
    kctl -n agent-swarm exec "${CLIENT_POD}" -- fortio curl -H "Host: catalog.swarm.local" "${GW_URL}${path}" 2>&1 \
      | tr -d '\r' | awk '/^$/{exit} {print}'
    echo ""
  done
} > "${OUT_DIR}/route-verification.txt"

# Verify each expected x-catalog-route header appeared.
grep -q "x-catalog-route: catalog-root" "${OUT_DIR}/route-verification.txt" || die "Route /catalog did not match catalog-root"
grep -q "x-catalog-route: catalog-product" "${OUT_DIR}/route-verification.txt" || die "Route /catalog/product?productId=42 did not match catalog-product"
grep -q "x-catalog-route: catalog-menu-items" "${OUT_DIR}/route-verification.txt" || die "Route /catalog/menu/items did not match catalog-menu-items"
log "All three L7 HTTPRoute rules verified."

# Capture Cilium socketLB trace events for catalog-bench-client -> agent-gateway-istio ClusterIP.
WORKER_CILIUM="$(kctl -n kube-system get pod -l k8s-app=cilium --field-selector "spec.nodeName=${CLUSTER_NAME}-worker" -o jsonpath='{.items[0].metadata.name}')"
log "Capturing Cilium socketLB trace events on ${WORKER_CILIUM}..."
(
  kctl -n kube-system exec "${WORKER_CILIUM}" -c cilium-agent -- timeout 8 cilium-dbg monitor -v -t trace-sock 2>&1 || true
) > "${OUT_DIR}/trace-sock-raw.txt" &
MON_PID=$!
sleep 2
for path in "/catalog" "/catalog/product?productId=42" "/catalog/menu/items"; do
  kctl -n agent-swarm exec "${CLIENT_POD}" -- fortio load -quiet -c 1 -n 3 -keepalive=false -H "Host: catalog.swarm.local" "${GW_URL}${path}" >/dev/null 2>&1 || true
done
wait "${MON_PID}" || true
grep -E "${GW_SVC_IP}|${GW_POD_IP}" "${OUT_DIR}/trace-sock-raw.txt" | head -n 24 > "${OUT_DIR}/ebpf-trace-sock.txt" || true

# Run matrix: 3 endpoints x 3 concurrencies x 2 connection modes x REPS repetitions.
ENDPOINTS=(
  "catalog|/catalog"
  "product|/catalog/product?productId=42"
  "menu_items|/catalog/menu/items"
)

run_cell() {
  local name="$1" path="$2" conc="$3" ka="$4" rep="$5"
  local mode="ka"
  [[ "${ka}" == "false" ]] && mode="noka"
  local out_json="${OUT_DIR}/raw/${name}_c${conc}_${mode}_r${rep}.json"

  # Short warmup
  kctl -n agent-swarm exec "${CLIENT_POD}" -- fortio load -quiet -qps 0 -c "${conc}" -t "${WARMUP}" \
    -keepalive="${ka}" -timeout 5s -H "Host: catalog.swarm.local" "${GW_URL}${path}" >/dev/null 2>&1

  # Measured run
  kctl -n agent-swarm exec "${CLIENT_POD}" -- fortio load -quiet -json - -qps 0 -c "${conc}" -t "${DURATION}" \
    -keepalive="${ka}" -r 0.00001 -p 50,90,99 -timeout 5s -H "Host: catalog.swarm.local" "${GW_URL}${path}" \
    > "${out_json}"
}

for rep in $(seq 1 "${REPS}"); do
  log "=== Repetition ${rep}/${REPS} ==="
  for entry in "${ENDPOINTS[@]}"; do
    IFS='|' read -r ep_name ep_path <<< "${entry}"
    for conc in ${CONCURRENCIES}; do
      if (( rep % 2 == 1 )); then
        modes=("true" "false")
      else
        modes=("false" "true")
      fi
      for ka in "${modes[@]}"; do
        log "  endpoint=${ep_name} (${ep_path}) c=${conc} keepalive=${ka} rep=${rep}"
        run_cell "${ep_name}" "${ep_path}" "${conc}" "${ka}" "${rep}"
      done
    done
  done
done

# Mixed simultaneous parallel test: all 3 endpoints called at the same time (8 connections each = 24 total parallel connections).
log "=== Simultaneous mixed parallel fanout (all 3 endpoints at once, 8 conns each = 24 total) ==="
for ka in "true" "false"; do
  mode="ka"
  [[ "${ka}" == "false" ]] && mode="noka"
  log "  mixed parallel keepalive=${ka} (3 x 8 = 24 concurrent connections)..."
  pids=()
  for entry in "${ENDPOINTS[@]}"; do
    IFS='|' read -r ep_name ep_path <<< "${entry}"
    (
      kctl -n agent-swarm exec "${CLIENT_POD}" -- fortio load -quiet -json - -qps 0 -c 8 -t "${DURATION}" \
        -keepalive="${ka}" -r 0.00001 -p 50,90,99 -timeout 5s -H "Host: catalog.swarm.local" "${GW_URL}${ep_path}" \
        > "${OUT_DIR}/raw/mixed_${ep_name}_c8_${mode}.json"
    ) &
    pids+=("$!")
  done
  for pid in "${pids[@]}"; do
    wait "${pid}"
  done
done

# Summarize all results into CSV and Markdown.
python3 - "${OUT_DIR}" <<'PY'
import csv
import glob
import json
import os
import statistics
import sys

out_dir = sys.argv[1]
raw_dir = os.path.join(out_dir, "raw")

def parse_fortio(path):
    with open(path) as f:
        d = json.load(f)
    dh = d["DurationHistogram"]
    pcts = {p["Percentile"]: p["Value"] * 1000.0 for p in dh.get("Percentiles", [])}
    ret = d.get("RetCodes", {})
    ok = ret.get("200", 0)
    total = sum(ret.values())
    return {
        "qps": d.get("ActualQPS", 0.0),
        "p50_ms": pcts.get(50, 0.0),
        "p90_ms": pcts.get(90, 0.0),
        "p99_ms": pcts.get(99, 0.0),
        "ok": ok,
        "non_200": total - ok,
        "bytes_avg": (d.get("Sizes", {}).get("Avg", 0.0)),
    }

rows = []
for fpath in sorted(glob.glob(os.path.join(raw_dir, "*.json"))):
    base = os.path.basename(fpath).replace(".json", "")
    m = parse_fortio(fpath)
    rows.append({"file": base, **m})

with open(os.path.join(out_dir, "runs.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["file", "qps", "p50_ms", "p90_ms", "p99_ms", "ok", "non_200", "bytes_avg"])
    w.writeheader()
    w.writerows(rows)

ep_labels = {
    "catalog": "/catalog",
    "product": "/catalog/product?productId=42",
    "menu_items": "/catalog/menu/items",
}

grouped = {}
for r in rows:
    if r["file"].startswith("mixed_"):
        continue
    # <ep>_c<conc>_<mode>_r<rep>
    parts = r["file"].rsplit("_", 3)
    key = (parts[0], int(parts[1][1:]), parts[2])
    grouped.setdefault(key, []).append(r)

lines = [
    "# Gateway API + Envoy Multi-Endpoint Benchmark Summary",
    "",
    "Path: `catalog-bench-client` Pod -> ClusterIP `agent-gateway-istio` (Cilium eBPF `socketLB` + `Host: BPF`) -> shared Envoy Gateway (`HTTPRoute` path routing) -> three distinct backend Pods (`catalog-root`, `catalog-product`, `catalog-menu`).",
    "",
    "## 1. Per-Endpoint Matrix (Keep-Alive vs. No Keep-Alive, Concurrency 1 / 8 / 64)",
    "",
    "Values are the median across repetitions (max-rate closed loop, `fortio load -qps 0`).",
    "",
    "| Endpoint | Concurrency | Keep-Alive req/s | Keep-Alive p50 ms | Keep-Alive p99 ms | No-Keep-Alive req/s | No-Keep-Alive p50 ms | No-Keep-Alive p99 ms | Throughput Gain (KA / No-KA) | HTTP Non-200 |",
    "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
]

for ep in ["catalog", "product", "menu_items"]:
    for c in [1, 8, 64]:
        ka_list = grouped.get((ep, c, "ka"), [])
        noka_list = grouped.get((ep, c, "noka"), [])
        if not ka_list or not noka_list:
            continue
        ka_qps = statistics.median(x["qps"] for x in ka_list)
        ka_p50 = statistics.median(x["p50_ms"] for x in ka_list)
        ka_p99 = statistics.median(x["p99_ms"] for x in ka_list)
        noka_qps = statistics.median(x["qps"] for x in noka_list)
        noka_p50 = statistics.median(x["p50_ms"] for x in noka_list)
        noka_p99 = statistics.median(x["p99_ms"] for x in noka_list)
        non200 = sum(x["non_200"] for x in ka_list + noka_list)
        ratio = ka_qps / noka_qps if noka_qps else 0.0
        lines.append(
            f"| `{ep_labels[ep]}` | {c} | {ka_qps:,.0f} | {ka_p50:.2f} | {ka_p99:.2f} | "
            f"{noka_qps:,.0f} | {noka_p50:.2f} | {noka_p99:.2f} | {ratio:.2f}x | {non200} |"
        )

lines += [
    "",
    "## 2. Simultaneous Mixed Parallel Fanout (All 3 Endpoints at Once, 8 Conns Each = 24 Total)",
    "",
    "| Mode | Endpoint | req/s | p50 ms | p99 ms | HTTP 200 | Non-200 |",
    "| :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
]

for mode_key, mode_label in [("ka", "Keep-alive"), ("noka", "No keep-alive")]:
    tot_qps = 0.0
    for ep in ["catalog", "product", "menu_items"]:
        fname = f"mixed_{ep}_c8_{mode_key}"
        match = next((x for x in rows if x["file"] == fname), None)
        if not match:
            continue
        tot_qps += match["qps"]
        lines.append(
            f"| {mode_label} | `{ep_labels[ep]}` | {match['qps']:,.0f} | {match['p50_ms']:.2f} | {match['p99_ms']:.2f} | {match['ok']:,} | {match['non_200']} |"
        )
    lines.append(f"| **{mode_label} combined** | **All 3 endpoints** | **{tot_qps:,.0f}** | - | - | - | - |")

summary_path = os.path.join(out_dir, "summary.md")
with open(summary_path, "w") as f:
    f.write("\n".join(lines) + "\n")
print("\n".join(lines))
PY

log "Results written to ${OUT_DIR}/summary.md"
