#!/usr/bin/env bash
# Shared constants and helpers for the dataplane latency experiment.
# Everything here is scoped to kind clusters whose name starts with "dp-" and to a
# dedicated kubeconfig file, so the lab's own clusters and the default kubeconfig
# are never read or written.
set -euo pipefail

DP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export DP_DIR

# Dedicated kubeconfig: kind would otherwise rewrite current-context in ~/.kube/config.
export DP_KUBECONFIG="${DP_KUBECONFIG:-${TMPDIR:-/tmp}/dp-experiment/kubeconfig}"

# Pinned versions.
export NODE_IMAGE="${NODE_IMAGE:-kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5}"
export CILIUM_VERSION="${CILIUM_VERSION:-1.20.5}"
export CILIUM_HELM_REPO="${CILIUM_HELM_REPO:-https://helm.cilium.io/}"
export FORTIO_IMAGE="${FORTIO_IMAGE:-fortio/fortio:1.77.0@sha256:516a4d9369652532ce85c1a7bb7893478fb8deb8f984df01d0a7cd7bcc3afeec}"

export BENCH_NS="dp-bench"
export RESULTS_DIR="${RESULTS_DIR:-${DP_DIR}/results}"

# Dataplanes under test.
#   baseline       kindnet + kube-proxy (kind defaults)                    -> cluster dp-baseline
#   cilium-kpr     Cilium, kubeProxyReplacement=true, socketLB,
#                  tunnel/vxlan (the lab's settings)                       -> cluster dp-cilium
#   cilium-bpfhost cilium-kpr plus bpf.masquerade=true (prerequisite for
#                  eBPF host routing)                                      -> cluster dp-cilium
# The two Cilium dataplanes are Helm profiles of ONE cluster (dp-cilium) that is switched
# between repetitions: the workstation's inotify limit did not leave room for a third
# kind cluster next to the clusters that were already running.
read -r -a DATAPLANES <<<"${DATAPLANES:-baseline cilium-kpr cilium-bpfhost}"
read -r -a CILIUM_PROFILES <<<"${CILIUM_PROFILES:-cilium-kpr cilium-bpfhost}"

log() {
  printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" >&2
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

# cluster_name <dataplane>: kind cluster that hosts the dataplane. Only ever dp-*.
cluster_name() {
  case "$1" in
    baseline) printf 'dp-baseline' ;;
    cilium | cilium-*)
      # DP_CILIUM_CLUSTER lets the follow-up sweep (scripts 10-13) use its own cluster, dp-sweep.
      [[ "${DP_CILIUM_CLUSTER:-dp-cilium}" == dp-* ]] || die "DP_CILIUM_CLUSTER must start with dp-"
      printf '%s' "${DP_CILIUM_CLUSTER:-dp-cilium}"
      ;;
    *) die "unknown dataplane '$1'" ;;
  esac
}

node_name() {
  printf '%s-control-plane' "$(cluster_name "$1")"
}

# kctl <dataplane> <kubectl args...>: always an explicit kubeconfig and context.
kctl() {
  local dp="$1"
  shift
  kubectl --kubeconfig "${DP_KUBECONFIG}" --context "kind-$(cluster_name "${dp}")" "$@"
}

# hctl <dataplane> <helm args...>
hctl() {
  local dp="$1"
  shift
  helm --kubeconfig "${DP_KUBECONFIG}" --kube-context "kind-$(cluster_name "${dp}")" "$@"
}

# node_exec <dataplane> <command...>: run a command in the kind node container.
node_exec() {
  local dp="$1"
  shift
  docker exec "$(node_name "${dp}")" "$@"
}

# cilium_exec <dataplane> <command...>: run a command in the cilium-agent container.
cilium_exec() {
  local dp="$1"
  shift
  kctl "${dp}" -n kube-system exec ds/cilium -c cilium-agent -- "$@"
}

# endpoint_flags <dataplane>: one line per Pod veth with the host-routing related flags that
# are compiled into the loaded cil_from_container program (its .rodata.config map).
# `bpftool net show` is scoped to the node's network namespace, so only this cluster's
# programs are listed.
endpoint_flags() {
  # shellcheck disable=SC2016
  cilium_exec "$1" sh -c '
    bpftool net show | grep cil_from_container | while read -r line; do
      dev="${line%% *}"
      id="$(printf "%s" "$line" | sed -E "s/.*prog_id ([0-9]+).*/\1/")"
      for m in $(bpftool prog show id "$id" | sed -n "s/.*map_ids //p" | tr "," " "); do
        if bpftool map show id "$m" | grep -q "rodata.config"; then
          flags="$(bpftool map dump id "$m" | grep -E "__config_enable_(bpf_host_routing|netkit|endpoint_routes)\"" | tr -s " " | tr "\n" " ")"
          echo "$dev prog_id $id: $flags"
        fi
      done
    done' | sed -e 's/\r$//'
}

# expected_host_routing <profile>: value of enable_bpf_host_routing the profile must produce.
expected_host_routing() {
  case "$1" in
    cilium-bpfhost) printf 'true' ;;
    *) printf 'false' ;;
  esac
}

# wait_for_endpoint_programs <profile>: after an agent restart the agent reports "Ok" before
# it has reloaded the per-endpoint programs. Block until every endpoint is "ready" and every
# loaded cil_from_container program carries the host-routing flag the profile expects.
wait_for_endpoint_programs() {
  local profile="$1" want flags not_ready
  want="$(expected_host_routing "${profile}")"
  for _ in $(seq 1 90); do
    flags="$(endpoint_flags "${profile}" 2>/dev/null || true)"
    not_ready="$(cilium_exec "${profile}" cilium-dbg endpoint list -o jsonpath='{[*].status.state}' 2>/dev/null |
      tr ' ' '\n' | grep -c -v -x 'ready' || true)"
    if [[ -n "${flags}" && "${not_ready}" == "0" ]] &&
      ! grep -v -q "\"__config_enable_bpf_host_routing\": ${want}" <<<"${flags}"; then
      return 0
    fi
    sleep 2
  done
  printf '%s\n' "${flags}" >&2
  die "Endpoint programs of ${profile} did not reach enable_bpf_host_routing=${want} within 180s."
}

is_cilium() {
  [[ "$1" == cilium || "$1" == cilium-* ]]
}

service_ip() {
  kctl "$1" -n "${BENCH_NS}" get svc fortio-server -o jsonpath='{.spec.clusterIP}'
}

pod_ip() {
  kctl "$1" -n "${BENCH_NS}" get pod "$2" -o jsonpath='{.status.podIP}'
}
