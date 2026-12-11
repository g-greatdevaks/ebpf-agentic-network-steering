#!/usr/bin/env bash
# Summarize the raw fortio JSON of one run into per-run TSV and a Markdown table.
# Usage: 06-summarize.sh <run-id>
# Writes, under results/raw/<run-id>/: per-run.tsv, summary.md, paired.tsv, paired-summary.md.
# Idempotent: all four files are regenerated from the raw JSON and sequence.log on every call.
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

RUN_ID="${1:?usage: 06-summarize.sh <run-id>}"
run_dir="${RESULTS_DIR}/raw/${RUN_ID}"
[[ -d "${run_dir}" ]] || die "No such run directory: ${run_dir}"

tsv="${run_dir}/per-run.tsv"
md="${run_dir}/summary.md"

printf 'dataplane\tmode\trep\trequested_qps\tactual_qps\trequests\tnon_200\tsockets\tavg_ms\tp50_ms\tp90_ms\tp99_ms\tp99.9_ms\n' >"${tsv}"
for f in "${run_dir}"/*/*-rep*.json; do
  [[ -s "${f}" ]] || continue
  dp="$(basename "$(dirname "${f}")")"
  base="$(basename "${f}" .json)"
  mode="${base%-rep*}"
  rep="${base##*-rep}"
  jq -r --arg dp "${dp}" --arg mode "${mode}" --arg rep "${rep}" '
    def pct(p): (.DurationHistogram.Percentiles[] | select(.Percentile == p) | .Value * 1000);
    def r3: (. * 1000 | round) / 1000;
    [ $dp, $mode, $rep,
      .RequestedQPS,
      (.ActualQPS | round),
      .DurationHistogram.Count,
      ([.RetCodes | to_entries[] | select(.key != "200") | .value] | add // 0),
      .SocketCount,
      (.DurationHistogram.Avg * 1000 | r3),
      (pct(50) | r3), (pct(90) | r3), (pct(99) | r3), (pct(99.9) | r3)
    ] | @tsv' "${f}" >>"${tsv}"
done

# Median and min..max over the repetitions of each (mode, dataplane).
jq -R -s -r '
  def median: sort | if length == 0 then null
    elif length % 2 == 1 then .[length / 2 | floor]
    else ((.[length / 2 - 1] + .[length / 2]) / 2) end;
  def r3: (. * 1000 | round) / 1000;
  def cell: "\(median | r3) (\(min | r3)..\(max | r3))";
  def order: {"ka-fixed": 0, "nc-fixed": 1, "ka-max": 2, "nc-max": 3};
  def dporder: {"baseline": 0, "cilium-kpr": 1, "cilium-bpfhost": 2,
                "sockmap-none": 3, "sockmap-scan": 4, "sockmap-redirect": 5};
  [ split("\n")[1:][] | select(length > 0) | split("\t")
    | { dp: .[0], mode: .[1], qps: (.[4] | tonumber), req: (.[5] | tonumber), bad: (.[6] | tonumber),
        p50: (.[9] | tonumber), p90: (.[10] | tonumber), p99: (.[11] | tonumber) } ]
  | group_by([.mode, .dp])
  | sort_by([(order[.[0].mode] // 9), (dporder[.[0].dp] // 9)])
  | ( "| Mode | Dataplane | Reps | Requests (sum) | Non-200 (sum) | Requests/s median (min..max) | p50 ms median (min..max) | p90 ms median (min..max) | p99 ms median (min..max) |",
      "|---|---|---|---|---|---|---|---|---|",
      ( .[] | "| \(.[0].mode) | \(.[0].dp) | \(length) | \(map(.req) | add) | \(map(.bad) | add) | \(map(.qps) | cell) | \(map(.p50) | cell) | \(map(.p90) | cell) | \(map(.p99) | cell) |" ) )
' "${tsv}" >"${md}"

# Paired view: every Cilium measurement has a baseline measurement of the same mode taken
# directly before or after it in the same phase (see sequence.log). The ratio
# Cilium / baseline of each pair removes most of the slow drift of the shared workstation.
paired="${run_dir}/paired.tsv"
paired_md="${run_dir}/paired-summary.md"
if [[ -s "${run_dir}/sequence.log" ]]; then
  printf 'phase\tmode\tprofile\tbaseline_rep\tcilium_rep\trps_ratio\tp50_ratio\tp90_ratio\tp99_ratio\n' >"${paired}"
  awk -F'\t' '
    FNR == NR { if (FNR > 1) { k = $1 "|" $2 "|" $3; qps[k] = $5; p50[k] = $10; p90[k] = $11; p99[k] = $12 } next }
    {
      n = split($0, kv, " "); phase = mode = dp = file = profile = ""
      for (i = 1; i <= n; i++) {
        split(kv[i], a, "=")
        if (a[1] == "phase") phase = a[2]; else if (a[1] == "mode") mode = a[2]
        else if (a[1] == "dataplane") dp = a[2]; else if (a[1] == "file") file = a[2]
        else if (a[1] == "profile") profile = a[2]
      }
      rep = file; sub(/^.*-rep/, "", rep); sub(/\.json$/, "", rep)
      key = phase "|" mode
      prof[key] = profile
      if (dp == "baseline") brep[key] = rep; else crep[key] = rep
      if (!(key in seen)) { seen[key] = 1; order[++cnt] = key }
    }
    END {
      for (j = 1; j <= cnt; j++) {
        key = order[j]; split(key, pm, "|")
        b = "baseline|" pm[2] "|" brep[key]; c = prof[key] "|" pm[2] "|" crep[key]
        if (!(b in qps) || !(c in qps)) continue
        printf "%s\t%s\t%s\t%s\t%s\t%.4f\t%.4f\t%.4f\t%.4f\n", pm[1], pm[2], prof[key], brep[key], crep[key],
          qps[c] / qps[b], p50[c] / p50[b], p90[c] / p90[b], p99[c] / p99[b]
      }
    }' "${tsv}" "${run_dir}/sequence.log" >>"${paired}"

  jq -R -s -r '
    def median: sort | if length == 0 then null
      elif length % 2 == 1 then .[length / 2 | floor]
      else ((.[length / 2 - 1] + .[length / 2]) / 2) end;
    def r3: (. * 1000 | round) / 1000;
    def cell: "\(median | r3) (\(min | r3)..\(max | r3))";
    def order: {"ka-fixed": 0, "nc-fixed": 1, "ka-max": 2, "nc-max": 3};
    def dporder: {"cilium-kpr": 1, "cilium-bpfhost": 2};
    [ split("\n")[1:][] | select(length > 0) | split("\t")
      | { mode: .[1], dp: .[2], rps: (.[5] | tonumber), p50: (.[6] | tonumber), p90: (.[7] | tonumber), p99: (.[8] | tonumber) } ]
    | group_by([.mode, .dp])
    | sort_by([(order[.[0].mode] // 9), (dporder[.[0].dp] // 9)])
    | ( "| Mode | Cilium profile / baseline | Pairs | Requests/s ratio median (min..max) | p50 ratio median (min..max) | p90 ratio median (min..max) | p99 ratio median (min..max) |",
        "|---|---|---|---|---|---|---|",
        ( .[] | "| \(.[0].mode) | \(.[0].dp) | \(length) | \(map(.rps) | cell) | \(map(.p50) | cell) | \(map(.p90) | cell) | \(map(.p99) | cell) |" ) )
  ' "${paired}" >"${paired_md}"
fi

cat "${md}"
if [[ -s "${run_dir}/paired-summary.md" ]]; then
  echo
  cat "${run_dir}/paired-summary.md"
fi
