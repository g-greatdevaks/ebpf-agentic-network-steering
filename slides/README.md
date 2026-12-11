# Slides and Local Demo Runner

## Intent

This directory holds the sources of the talk deck for "eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms" (ONE Summit Japan 2026, Tokyo, Japan), and a small local runner that starts the demo commands from the deck. This document describes how the deck is built, how it is served, which commands the runner can start, and what protects the runner.

## Scope

- The deck is one self-contained HyperText Markup Language (HTML) file with 22 slides: 20 talk slides and 2 appendix slides. The slide sequence and the sources of the numbers are in [`outline.md`](outline.md).
- The runner is a presenter aid for one workstation. It listens on the loopback address only and is not a general-purpose service.
- The demo commands act on the lab cluster `agentic-steering-v2` (running the Sidecarless extended Berkeley Packet Filter (eBPF)-Powered Dataplane and Layer 7 (L7) steering stack) and on the Apigee Emulator container. They do not change the cluster configuration.

## Layout

| Path | Role |
| :-- | :-- |
| [`build.py`](build.py) | Generates the deck, the standalone charts, and the speaker notes. |
| [`serve.py`](serve.py) | Serves the deck on `127.0.0.1` and starts the commands of `commands.json`. |
| [`commands.json`](commands.json) | The complete list of commands that the runner can start. |
| [`src/`](src/) | Style sheets, the deck script, the QR code, and the speaker portraits. |
| `index.html` | The generated public deck, without the conference logo. |
| `index.local.html` | The generated presenter deck with the conference logo. Git ignores this file. |
| [`google-slides-notes.md`](google-slides-notes.md) | The generated speaker notes for every slide. |
| [`charts/`](charts/) | The generated diagrams and charts as standalone Scalable Vector Graphics (SVG) files. |
| [`outline.md`](outline.md) | The slide sequence, architectural notes, and the sources of the numbers. |

## Rebuilding the Deck

All commands are run from the repository root.

```bash
python3 ./slides/build.py
```

`build.py` uses only the Python standard library. It reads every measured number at build time, so a slide cannot drift from its source file:

| Source | Used For |
| :-- | :-- |
| `results/incluster-20261210/` (`requests.csv`, `distribution.csv`, `pipelines.csv`, `deadline_requests.csv`, `deadline_pipelines.csv`, `context_window_requests.csv`, `context-window-pods.txt`, `memory.csv`, `meta.json`, `ebpf-evidence.txt`) | Latency, threshold breaches, HTTP status counts, stalled pipelines, the context-window result, container memory, and the socket trace. Percentiles are computed by the function `pct()` in `build.py`. |
| `experiments/dataplane/results/raw/run-20261210/summary.md` | Cilium compared with kindnet and kube-proxy. |
| `experiments/dataplane/results/raw/sockmap-20261210/summary.md` | The first socket-map bypass experiment, and the time of one hop. |
| `experiments/dataplane/results/raw/sweep-sockmap-20261210/summary.md` | The payload sweep and the token-stream test of the socket-map bypass. |
| `experiments/dataplane/results/raw/sweep-sockmap-b2-20261210/summary.md` | The concurrency sweep of the socket-map bypass. |
| `experiments/dataplane/results/raw/sweep-cilium-20261210/summary.md` | The Cilium settings that were changed one at a time. |
| `results/gateway-endpoints-20261210/summary.md` | The three-endpoint Gateway Application Programming Interface (API) and Envoy parallel benchmark (`/catalog`, `/catalog/product?productId=42`, `/catalog/menu/items`). |

The few values without a machine-readable source are constants at the top of `build.py`, and each constant carries a comment that names its source. The build stops with an error when a source file lacks an expected row or when `commands.json` and the dataset name different clusters.

### Public and Presenter Builds

- **`slides/index.html`:** The public deck, without the conference logo.
- **`slides/index.local.html`:** The presenter deck. `build.py` writes it only when `slides/assets/one-summit-logo.svg` is present. Git ignores both the logo and this file. `serve.py` serves this file when it exists, and `index.html` otherwise.

## Running the Deck

```bash
python3 ./slides/serve.py --port 8788
```

The runner prints one address that contains a random token. The deck opens from that address. Opening `slides/index.html` directly as a file also works; the Run buttons then stay disabled and every command can be copied instead.

### Before the Talk

1. Rebuild the deck with `python3 ./slides/build.py`.
2. Point the Apigee API proxy at the lab cluster, and keep the emulator running:

   ```bash
   UPSTREAM_PORT=28080 ./apigee/scripts/deploy.sh
   ```

   The default of `deploy.sh` is port `18080`, which belongs to the default cluster name. [`apigee/README.md`](../apigee/README.md) describes the emulator scripts.
3. Start the runner, open the printed address in the browser that will be used on stage, and start one command with its Run button.

### Demo Commands

| Slide | Command id | Command | Time Limit |
| :-- | :-- | :-- | :-- |
| 13 | `check-ebpf-incluster` | `CLUSTER_NAME=agentic-steering-v2 ./demo/check-ebpf-incluster.sh` | 90 seconds |
| 13 | `pod-status` | `kubectl --context kind-agentic-steering-v2 get pods,gateway,httproute,inferencepool -n agent-swarm -o wide` | 30 seconds |
| 14 | `show-steering-incluster` | `CLUSTER_NAME=agentic-steering-v2 ./demo/show-steering-incluster.sh` | 180 seconds |
| 14 | `show-steering-deadline` | `CLUSTER_NAME=agentic-steering-v2 ./demo/show-steering-incluster.sh --deadline` | 180 seconds |
| 18 | `apigee-demo` | `./apigee/scripts/demo.sh` | 240 seconds |

The two in-cluster scripts read only `CLUSTER_NAME` from the environment. They do not use the host ports of the gateway or of the Hubble user interface, because the swarm client runs inside the cluster. The Hubble user interface of the lab cluster is at `http://127.0.0.1:28120`.

`./apigee/scripts/demo.sh` is meant to run once. A second run within the same minute waits for the next quota interval before it starts, which is why its time limit is 240 seconds.

### Full Benchmark

The full benchmark takes several minutes, so the deck has no button for it. It is run by hand, and the output directory in this example is ignored by Git:

```bash
CLUSTER_NAME=agentic-steering-v2 ./demo/bench-incluster.sh results/runs/rehearsal
```

Running the benchmark with the directory `results/incluster-20261210` as its argument replaces the dataset that the deck quotes. The deck then needs a rebuild and a review of every slide.

## Safety Properties of the Runner

The runner starts programs on the workstation, so it is deliberately narrow:

- **Loopback only:** The runner binds to `127.0.0.1`. The address is fixed in the code and has no option.
- **Token on every request:** A random token is created at start. A request without it is answered with HTTP `401`.
- **Commands by id only:** The browser sends the id of an entry of `commands.json`. It cannot send a command, an argument, or an environment variable.
- **No shell:** Commands are started from argument lists in the repository root, with a small fixed environment plus the variables of the entry. Only the variables `CLUSTER_NAME`, `SWARM_NS`, `GATEWAY_HOST_PORT`, and `HUBBLE_UI_HOST_PORT` are accepted.
- **Programs:** An entry can start `kubectl`, `python3` with a script inside the repository, or an executable script inside the repository.
- **Read-only `kubectl`, one cluster:** A `kubectl` entry must begin with `kubectl --context kind-<CLUSTER_NAME> get`, where `<CLUSTER_NAME>` is the value of the entry itself (`agentic-steering` when the entry sets none). No later argument may name another context, cluster, server, kubeconfig file, or user. An entry therefore reads from the `kind` cluster that it names and from nothing else.
- **One command at a time, with a time limit:** The Stop button ends the command and everything that the command started.
- **Same origin only:** Requests with a foreign `Origin` or `Host` header are refused.
- **Log:** Every run is written to `slides/runner.log`, or to the file given with `--log`.

## Verification Notes

- **Layout:** Every slide of the public build was rendered from the file `slides/index.html` in a headless browser at 1920 by 1080 pixels and checked for overflow, overlap, and clipped text.
- **Demo commands:** All five commands were started through the HTTP interface of the runner and returned the expected output on the lab cluster. The Run buttons of the served deck were not exercised in a browser as part of this check, which is why the step list above includes it.
- **Runner rules:** The checks of `commands.json` were exercised with entries that must be refused, such as another `kubectl` context, a second `--context` argument, a verb other than `get`, and a program outside the repository.
- **Hygiene:** `./scripts/lint.sh` checks the syntax of the scripts and the JSON files, and searches the repository for internal strings.

## Limitations

- **One workstation:** The deck and the runner were verified on the presenter workstation only.
- **Live output varies:** The demo commands send real requests, so replica names, latencies, and token counts differ from run to run. Slides 15 and 16 show the stored results of the full run.
- **Runner log:** `slides/runner.log` contains the output of the demo commands. It is a local file and is not meant to be committed. The option `--log` writes it to another place.
