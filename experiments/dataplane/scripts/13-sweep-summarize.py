#!/usr/bin/env python3
"""Summarize a run of the follow-up sweep (11-sweep-sockmap.sh or 12-sweep-cilium.sh).

Usage: 13-sweep-summarize.py <run-directory>
Writes <run-directory>/summary.md and prints it. Python standard library only.

Every table cell is "median (smallest..largest)" over the repetitions or blocks.
Ratios are computed per repetition (part B: variants of the same repetition; part A: a tweak
block divided by the nearest "asis" block) and then shown as median (smallest..largest).
"""
import glob
import json
import os
import re
import statistics
import sys

VARIANTS = ["sockmap-none", "sockmap-scan", "sockmap-redirect"]
PROFILES = ["asis", "nometrics", "nohubble", "native", "bpfhost", "netkit"]


def fmt(values, digits=3):
    values = [v for v in values if v is not None]
    if not values:
        return "n/a"
    return "%.*f (%.*f..%.*f)" % (digits, statistics.median(values), digits, min(values), digits, max(values))


def fortio(path):
    with open(path) as handle:
        data = json.load(handle)
    pct = {p["Percentile"]: p["Value"] * 1000 for p in data["DurationHistogram"]["Percentiles"]}
    bad = sum(v for k, v in data["RetCodes"].items() if k != "200")
    return {
        "rps": data["ActualQPS"],
        "n": data["DurationHistogram"]["Count"],
        "bad": bad,
        "p50": pct.get(50), "p90": pct.get(90), "p99": pct.get(99),
        "resp_bytes": data.get("Sizes", {}).get("Avg"),
        "sockets": data.get("SocketCount"),
    }


def counters(path):
    """Returns the per-cell change of the agent's counters, or None without an agent."""
    if not os.path.exists(path):
        return None
    lines = open(path).read().splitlines()
    parsed = []
    for line in lines:
        pairs = re.findall(r"(dlp_[a-z_]+) (\d+)", line)
        parsed.append({k: int(v) for k, v in pairs})
    if len(parsed) < 2 or not parsed[0] or not parsed[1]:
        return None
    return {k: parsed[1][k] - parsed[0].get(k, 0) for k in parsed[1]}


def ratio_rows(per_rep, pairs, keys):
    rows = []
    for num, den in pairs:
        cells = []
        for key in keys:
            ratios = [per_rep[rep][num][key] / per_rep[rep][den][key] for rep in sorted(per_rep)
                      if num in per_rep[rep] and den in per_rep[rep] and per_rep[rep][den].get(key)]
            cells.append(fmt(ratios))
        rows.append((num, den, cells))
    return rows


def summarize_sockmap(run):
    out = []
    names = set()
    for path in glob.glob(os.path.join(run, "sockmap-*", "*-rep*.json")):
        names.add(re.sub(r"-rep\d+(\.stream)?\.json$", "", os.path.basename(path)))
    fortio_cells = sorted(n for n in names if "stream" not in n)
    stream_cells = sorted(n for n in names if "stream" in n)

    out += ["## Request/response cells (fortio, max rate)", "",
            "| Cell | Variant | Reps | Requests | Non-200 | Response bytes | Requests/s | p50 ms | p90 ms | p99 ms |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    ratio_out = ["", "## Ratios per repetition (median (smallest..largest))", "",
                 "| Cell | Ratio | Requests/s | p50 | p99 |", "|---|---|---|---|---|"]
    counter_out = ["", "## Agent counters per cell (sum of the changes over the repetitions)", "",
                   "| Cell | Variant | sockets enrolled | sk_msg runs | redirected | bytes | bytes per run | matches |",
                   "|---|---|---|---|---|---|---|---|"]
    for cell in fortio_cells:
        per_rep = {}
        for variant in VARIANTS:
            runs = []
            csum = {}
            for path in sorted(glob.glob(os.path.join(run, variant, cell + "-rep*.json"))):
                rep = int(re.search(r"-rep(\d+)\.json$", path).group(1))
                result = fortio(path)
                runs.append(result)
                per_rep.setdefault(rep, {})[variant] = result
                delta = counters(path[:-5] + ".counters.txt")
                if delta:
                    for key, value in delta.items():
                        csum[key] = csum.get(key, 0) + value
            if not runs:
                continue
            out.append("| %s | %s | %d | %d | %d | %s | %s | %s | %s | %s |" % (
                cell, variant, len(runs), sum(r["n"] for r in runs), sum(r["bad"] for r in runs),
                "%.0f" % statistics.median(r["resp_bytes"] for r in runs),
                fmt([r["rps"] for r in runs], 0), fmt([r["p50"] for r in runs]),
                fmt([r["p90"] for r in runs]), fmt([r["p99"] for r in runs])))
            if csum:
                runs_n = csum.get("dlp_runs", 0)
                counter_out.append("| %s | %s | %d | %d | %d | %d | %s | %d |" % (
                    cell, variant, csum.get("dlp_enrolled", 0), runs_n, csum.get("dlp_redirected", 0),
                    csum.get("dlp_bytes", 0), "%.0f" % (csum.get("dlp_bytes", 0) / runs_n) if runs_n else "n/a",
                    csum.get("dlp_matches", 0)))
        for num, den, cells in ratio_rows(per_rep, [("sockmap-redirect", "sockmap-none"),
                                                    ("sockmap-redirect", "sockmap-scan"),
                                                    ("sockmap-scan", "sockmap-none")], ["rps", "p50", "p99"]):
            ratio_out.append("| %s | %s / %s | %s |" % (cell, num, den, " | ".join(cells)))

    stream_out = []
    if stream_cells:
        stream_out += ["", "## Streamed traffic (tools/stream.py)", "",
                       "| Cell | Variant | Reps | Stream time ms (median stream) | Frames/s | recv() calls per stream | "
                       "Frame latency us p50 | p90 | p99 |", "|---|---|---|---|---|---|---|---|---|"]
        keys = ["stream_total_ms_p50", "chunks_per_second_at_p50", "chunk_latency_us_p50", "chunk_latency_us_p99"]
        stream_ratio = ["", "| Cell | Ratio | Stream time | Frames/s | Frame latency p50 | Frame latency p99 |",
                        "|---|---|---|---|---|---|"]
        for cell in stream_cells:
            per_rep = {}
            for variant in VARIANTS:
                runs = []
                csum = {}
                for path in sorted(glob.glob(os.path.join(run, variant, cell + "-rep*.stream.json"))):
                    rep = int(re.search(r"-rep(\d+)\.stream\.json$", path).group(1))
                    result = json.load(open(path))
                    runs.append(result)
                    per_rep.setdefault(rep, {})[variant] = result
                    delta = counters(path[:-12] + ".counters.txt")
                    if delta:
                        for key, value in delta.items():
                            csum[key] = csum.get(key, 0) + value
                if not runs:
                    continue
                stream_out.append("| %s | %s | %d | %s | %s | %s | %s | %s | %s |" % (
                    cell, variant, len(runs), fmt([r["stream_total_ms_p50"] for r in runs]),
                    fmt([r["chunks_per_second_at_p50"] for r in runs], 0),
                    fmt([r["recv_calls_per_stream_p50"] for r in runs], 0),
                    fmt([r["chunk_latency_us_p50"] for r in runs], 1), fmt([r["chunk_latency_us_p90"] for r in runs], 1),
                    fmt([r["chunk_latency_us_p99"] for r in runs], 1)))
                if csum:
                    runs_n = csum.get("dlp_runs", 0)
                    counter_out.append("| %s | %s | %d | %d | %d | %d | %s | %d |" % (
                        cell, variant, csum.get("dlp_enrolled", 0), runs_n, csum.get("dlp_redirected", 0),
                        csum.get("dlp_bytes", 0), "%.0f" % (csum.get("dlp_bytes", 0) / runs_n) if runs_n else "n/a",
                        csum.get("dlp_matches", 0)))
            for num, den, cells in ratio_rows(per_rep, [("sockmap-redirect", "sockmap-none"),
                                                        ("sockmap-redirect", "sockmap-scan"),
                                                        ("sockmap-scan", "sockmap-none")], keys):
                stream_ratio.append("| %s | %s / %s | %s |" % (cell, num, den, " | ".join(cells)))
        stream_out += stream_ratio
    return out + ratio_out + stream_out + counter_out


def summarize_cilium(run):
    blocks = []
    for path in sorted(glob.glob(os.path.join(run, "block*-*"))):
        if not os.path.isdir(path):
            continue
        match = re.match(r"block(\d+)-(.+)$", os.path.basename(path))
        blocks.append((int(match.group(1)), match.group(2), path))
    cells = sorted({os.path.basename(p)[:-5] for _, _, d in blocks for p in glob.glob(os.path.join(d, "*.json"))})
    data = {(num, cell): fortio(os.path.join(path, cell + ".json"))
            for num, _, path in blocks for cell in cells if os.path.exists(os.path.join(path, cell + ".json"))}
    out = ["Blocks in the order measured: " + ", ".join("%02d %s" % (n, p) for n, p, _ in blocks), "",
           "## Per profile", "",
           "| Cell | Profile | Blocks | Requests | Non-200 | Requests/s | p50 ms | p90 ms | p99 ms |",
           "|---|---|---|---|---|---|---|---|---|"]
    for cell in cells:
        for profile in PROFILES:
            runs = [data[(n, cell)] for n, p, _ in blocks if p == profile and (n, cell) in data]
            if runs:
                out.append("| %s | %s | %d | %d | %d | %s | %s | %s | %s |" % (
                    cell, profile, len(runs), sum(r["n"] for r in runs), sum(r["bad"] for r in runs),
                    fmt([r["rps"] for r in runs], 0), fmt([r["p50"] for r in runs]),
                    fmt([r["p90"] for r in runs]), fmt([r["p99"] for r in runs])))

    def nearest(num, reference):
        candidates = [n for n, p, _ in blocks if p == reference]
        return min(candidates, key=lambda n: (abs(n - num), n)) if candidates else None

    out += ["", "## Paired: tweak block divided by the nearest reference block", "",
            "| Cell | Tweak / reference | Pairs (block distance) | p50 ratio | p90 ratio | p99 ratio |",
            "|---|---|---|---|---|---|"]
    for cell in cells:
        for profile, reference in [(p, "asis") for p in PROFILES if p != "asis"] + [("netkit", "bpfhost")]:
            ratios = {"p50": [], "p90": [], "p99": []}
            distances = []
            for num, prof, _ in blocks:
                ref = nearest(num, reference)
                if prof != profile or ref is None or (num, cell) not in data or (ref, cell) not in data:
                    continue
                distances.append(abs(num - ref))
                for key in ratios:
                    ratios[key].append(data[(num, cell)][key] / data[(ref, cell)][key])
            if distances:
                out.append("| %s | %s / %s | %d (%s) | %s | %s | %s |" % (
                    cell, profile, reference, len(distances), ",".join(str(d) for d in distances),
                    fmt(ratios["p50"]), fmt(ratios["p90"]), fmt(ratios["p99"])))
    return out


def main():
    run = sys.argv[1].rstrip("/")
    if glob.glob(os.path.join(run, "block*-*")):
        lines = summarize_cilium(run)
    else:
        lines = summarize_sockmap(run)
    text = "\n".join(lines) + "\n"
    with open(os.path.join(run, "summary.md"), "w") as handle:
        handle.write(text)
    sys.stdout.write(text)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main()
