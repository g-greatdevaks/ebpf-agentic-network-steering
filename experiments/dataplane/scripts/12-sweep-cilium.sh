#!/usr/bin/env bash
# Follow-up sweep, part A: Cilium tweaks, one at a time, against "Cilium as is".
#
# Usage: 12-sweep-cilium.sh <run-id> <profile> [<profile> ...]
#   profiles are those of 10-sweep-profile.sh: asis nometrics nohubble native bpfhost netkit
#
# Every profile on the command line is one "block": switch dp-sweep to the profile, record
# the proof of the active settings, then measure the cells below. The script can be called
# several times with the same run-id; blocks are numbered in the order they were measured
# (results/raw/<run-id>/block<NN>-<profile>/), and scripts/13-sweep-summarize.py compares
# every tweak block with the nearest "asis" block.
#
# Cells (client Pod -> ClusterIP -> server Pod on the same Node, 8 connections):
#   nc-64B, nc-16KiB   new TCP connection per request, NC_QPS requests per second
#   ka-64B, ka-16KiB   keep-alive, KA_QPS requests per second
# The response carries the payload (GET /echo?size=N).
#
# In every block the kernel is checked for eBPF programs of the socket-map agent; the
# result is written to bpf-guard-check.log (expected: none).
set -euo pipefail

export DP_CILIUM_CLUSTER="${DP_CILIUM_CLUSTER:-dp-sweep}"
# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

dp=cilium
RUN_ID="${1:?usage: 12-sweep-cilium.sh <run-id> <profile> [<profile> ...]}"
shift
[[ $# -gt 0 ]] || die "give at least one profile"
DURATION="${DURATION:-6s}"
WARMUP="${WARMUP:-1s}"
CONNS="${CONNS:-8}"
KA_QPS="${KA_QPS:-4000}"
NC_QPS="${NC_QPS:-1500}"

out_root="${RESULTS_DIR}/raw/${RUN_ID}"
mkdir -p "${out_root}"
if [[ ! -e "${out_root}/run-info.txt" ]]; then
  {
    printf 'run_id=%s\nstarted_utc=%s\n' "${RUN_ID}" "$(date -u +%FT%TZ)"
    printf 'cluster=%s duration=%s warmup=%s conns=%s ka_qps=%s nc_qps=%s\n' \
      "$(cluster_name "${dp}")" "${DURATION}" "${WARMUP}" "${CONNS}" "${KA_QPS}" "${NC_QPS}"
    printf 'kernel=%s cpus=%s\n' "$(uname -r | sed -E 's/-.*//')" "$(nproc)"
  } >"${out_root}/run-info.txt"
fi

scrub() {
  sed -E -e 's/\r$//' -e "s/$(uname -r | sed -E 's/[.]/\\./g')/$(uname -r | sed -E 's/-.*//')/g"
}

census() {
  # shellcheck disable=SC2016
  cilium_exec "${dp}" sh -c '
    p=$(bpftool prog show 2>/dev/null | grep -c -E "name (enroll_sockets|guard_prompt) ")
    m=$(bpftool map show 2>/dev/null | grep -c ": sockhash ")
    echo "guard_programs=$p sockhash_maps=$m"' | tr -d '\r'
}

cell() {
  # cell <name> <keepalive> <qps> <size>
  local name="$1" keepalive="$2" qps="$3" size="$4"
  local out="${bdir}/${name}.json"
  local cmd=(fortio load -quiet -json - -qps "${qps}" -c "${CONNS}" -keepalive="${keepalive}"
    -r 0.00001 -p 50,90,99,99.9 -timeout 5s)
  log "block=${block} profile=${profile} cell=${name}"
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- "${cmd[@]}" -t "${WARMUP}" "http://${svc}:8080/echo?size=${size}" >/dev/null 2>&1 || true
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- "${cmd[@]}" -t "${DURATION}" "http://${svc}:8080/echo?size=${size}" \
    >"${out}" 2>"${out%.json}.log"
  printf '%s block=%s profile=%s cell=%s loadavg1=%s\n' "$(date -u +%FT%TZ)" "${block}" "${profile}" "${name}" \
    "$(cut -d' ' -f1 /proc/loadavg)" >>"${out_root}/sweep-sequence.log"
}

for profile in "$@"; do
  # A file named STOP in the run directory ends the run cleanly before the next block.
  if [[ -e "${out_root}/STOP" ]]; then
    log "STOP file found; not starting block for '${profile}'."
    break
  fi
  last="$(find "${out_root}" -maxdepth 1 -type d -name 'block*' | sed -E 's/.*block([0-9]+)-.*/\1/' | sort -n | tail -n 1)"
  block="$(printf '%02d' $((10#${last:-0} + 1)))"

  if ! "${DP_DIR}/scripts/10-sweep-profile.sh" "${profile}" 2>"${out_root}/block${block}-${profile}.switch.log"; then
    log "Profile '${profile}' could not be activated; see block${block}-${profile}.switch.log"
    mv "${out_root}/block${block}-${profile}.switch.log" "${out_root}/FAILED-block${block}-${profile}.switch.log"
    continue
  fi
  bdir="${out_root}/block${block}-${profile}"
  mkdir -p "${bdir}"
  mv "${out_root}/block${block}-${profile}.switch.log" "${bdir}/switch.log"

  # Proof of the active settings for this block.
  cilium_exec "${dp}" cilium-dbg status --verbose | scrub >"${bdir}/cilium-status-verbose.txt"
  grep -E '^(KubeProxyReplacement|Cilium|Routing|Attach Mode|Device Mode|Masquerading|Hubble):|^  (Socket LB|Socket LB Coverage):' \
    "${bdir}/cilium-status-verbose.txt" >"${bdir}/cilium-status-key-lines.txt" || true
  kctl "${dp}" -n kube-system get configmap cilium-config -o yaml |
    grep -E '^  (bpf-lb-sock|enable-bpf-masquerade|kube-proxy-replacement|routing-mode|tunnel-protocol|datapath-mode|enable-hubble|hubble-metrics|ipv4-native-routing-cidr|auto-direct-node-routes):' \
      >"${bdir}/cilium-config-key-lines.txt" || true
  endpoint_flags "${dp}" >"${bdir}/endpoint-program-config-flags.txt" 2>/dev/null || true
  cilium_exec "${dp}" bpftool net show 2>/dev/null | scrub >"${bdir}/bpftool-net-show.txt" || true
  printf '%s block=%s profile=%s expected=absent %s\n' "$(date -u +%FT%TZ)" "${block}" "${profile}" "$(census)" \
    >>"${out_root}/bpf-guard-check.log"

  svc="$(service_ip "${dp}")"
  sleep 3
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
    fortio curl -quiet "http://${svc}:8080/echo?size=16" >/dev/null 2>&1 ||
    die "Service not reachable after switching to ${profile}"

  cell nc-64B false "${NC_QPS}" 64
  cell nc-16KiB false "${NC_QPS}" 16384
  cell ka-64B true "${KA_QPS}" 64
  cell ka-16KiB true "${KA_QPS}" 16384
done
log "Raw results in ${out_root}"
