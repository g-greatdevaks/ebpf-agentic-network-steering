# Apigee in Front of the Inference Gateway (Local Emulator Demo)

This directory adds one optional part to the lab: an Apigee Application Programming Interface (API) proxy that sits in front of the shared Envoy gateway of the lab. It shows where API management fits next to the model-aware steering of the talk. Apigee handles the north-south concerns (who is calling, and how much each consumer may use), and the in-cluster stack described in the [main README](../README.md) keeps handling the east-west concern (which model replica serves the request).

The demo runs on the workstation with the [Apigee Emulator](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-emulator), a Docker image that Google publishes for local development and testing of API proxies. It does not use a Google Cloud project, an Apigee organization, or any credentials.

## Objectives

- **Place Apigee in the Request Path:** Send a request from a client through an Apigee API proxy to the steered route of the lab, and confirm that a model replica chosen by the llm-d Endpoint Picker (EPP) serves it.
- **Identify the Consumer:** Reject a request that carries no API key before it reaches the cluster.
- **Limit Usage per Consumer in Tokens:** Reject a consumer app that has used its Large Language Model (LLM) token budget, while a second consumer app is still served.
- **State the Limits:** Separate what the emulator demonstrates from what only a real Apigee runtime can demonstrate.

## Scope and Disclaimer

> [!IMPORTANT]
> **Scope of the Emulator:** The emulator is a local development tool and not a production runtime. The Apigee documentation states that the emulator simulates an Apigee installation "for testing purposes", and that it "does not replace an Apigee installation for testing and does not have identical functionality" ([What is Apigee Emulator](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-emulator)). The results in this directory show that the listed policies execute in the emulator against the lab gateway. They are not a statement about the latency, the scale, or the availability of Apigee.

- All prompts and payloads are synthetic, and the model backend is the Central Processing Unit (CPU)-based simulator of the lab.
- The scripts only send ordinary Hypertext Transfer Protocol (HTTP) requests to the existing gateway. They do not change the kind cluster.
- Both emulator ports are published on `127.0.0.1` only.

## Background

The Apigee documentation describes Apigee as an API proxy layer that sits between backend services and internal or external clients, with policies for security, rate limiting, and quotas ([What is Apigee?](https://docs.cloud.google.com/apigee/docs/api-platform/get-started/what-apigee)). The lab gateway answers a different question. The Envoy gateway and the llm-d EPP decide which replica serves a request, based on queue depth, Key-Value (KV) cache usage, and prefix affinity, as the main README describes. That decision uses replica metrics. It does not use the identity of the consumer or a budget per consumer.

The two layers therefore complement each other:

| Layer | Question it answers | Component in this demo |
| :-- | :-- | :-- |
| North-south API management | Which consumer is calling, and is it within its request and token limits? | Apigee API proxy `swarm-inference` (Apigee Emulator) |
| East-west model-aware steering | Which model replica should serve this request right now? | Shared Envoy gateway, Kubernetes Gateway API, llm-d EPP |
| Dataplane | How do packets reach Services and Pods? | Cilium with its extended Berkeley Packet Filter (eBPF) dataplane |

## Architecture

Apigee is a separate hop in front of the gateway. It is not attached to the Envoy gateway as an extension, and the steered route of the lab is unchanged.

```mermaid
flowchart TD
    client["Client or agent (curl)"]

    subgraph emulator["Apigee Emulator container: north-south API management"]
        proxy["API proxy swarm-inference: VerifyAPIKey, PromptTokenLimit, Quota, LLMTokenQuota"]
    end

    subgraph cluster["kind cluster of the lab: Cilium eBPF dataplane, no kube-proxy, no sidecars"]
        gateway["Shared Envoy gateway (Kubernetes Gateway API), route steered.swarm.local"]
        epp["llm-d Endpoint Picker"]
        sim0["vllm-sim-0"]
        sim1["vllm-sim-1"]
        sim2["vllm-sim-2"]
    end

    client -->|"127.0.0.1:19998/v1 with header x-api-key"| proxy
    proxy -->|"gateway host port (UPSTREAM_PORT), Host: steered.swarm.local, API key removed"| gateway
    gateway -.->|"gRPC ext_proc: which replica?"| epp
    gateway --> sim0
    gateway --> sim1
    gateway --> sim2
```

The request passes through the following steps:

1. The client calls `http://127.0.0.1:19998/v1/chat/completions` with the header `x-api-key`.
2. The API proxy runs four policies in the request flow, in this order:

   | Policy file | Policy type | Purpose |
   | :-- | :-- | :-- |
   | `verify-api-key.xml` | [VerifyAPIKey](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/verify-api-key-policy) | Resolves the consumer app from the API key. A missing or unknown key ends the request with HTTP `401`. |
   | `prompt-token-limit.xml` | [PromptTokenLimit](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/prompt-token-limit-policy) | Counts the tokens of the prompt and limits their rate per consumer app (`1000pm`). |
   | `request-quota.xml` | [Quota](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/quota-policy) | Limits requests per consumer app. The limit is read from the API product (`30` per minute). |
   | `llm-token-quota-enforce.xml` | [LLMTokenQuota](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/llm-token-quota-policy) | Rejects the request with HTTP `429` when the consumer app has used its token budget (`60` tokens per minute). |

3. In the target request flow, `prepare-upstream.xml` removes the API key and sets the flow variable `target.header.host`, which the [flow variables reference](https://docs.cloud.google.com/apigee/docs/api-platform/reference/variables-reference) documents as the variable that sets the `Host` header of the request to the target. The gateway selects the `HTTPRoute` by this header. The request goes to the gateway host port that `UPSTREAM_PORT` names, which is `18080` by default.
4. The gateway and the EPP select a replica exactly as they do without Apigee.
5. In the response flow, `llm-token-quota-count.xml` reads `usage.total_tokens` from the OpenAI-compatible response and adds it to the token budget of the consumer app. `response-headers.xml` adds four `x-apigee-*` headers that expose what Apigee resolved and counted. These headers are a demo aid.

The token budget (`60` per minute) and the request quota are small on purpose, so that a limit is reached within a few requests during a live demonstration.

## Layout

| Path | Role |
| :-- | :-- |
| [`scripts/start.sh`](scripts/start.sh) | Starts the emulator container (pinned image) and waits until it is ready. |
| [`scripts/deploy.sh`](scripts/deploy.sh) | Resets the emulator, then deploys the API proxy and the test resources. |
| [`scripts/demo.sh`](scripts/demo.sh) | Sends the demonstration requests and checks every result. |
| [`scripts/stop.sh`](scripts/stop.sh) | Removes the emulator container and its data volume. |
| [`scripts/lib.sh`](scripts/lib.sh) | Settings and helper functions shared by the scripts. |
| [`src/main/apigee/apiproxies/swarm-inference/`](src/main/apigee/apiproxies/swarm-inference/apiproxy/) | The API proxy: proxy endpoint, target endpoint, and seven policies. |
| [`src/main/apigee/environments/local/`](src/main/apigee/environments/local/) | The environment: deployment list, target server (host and port of the gateway), and the property set with the `Host` header. |
| [`src/main/apigee/tests/swarm-consumers/`](src/main/apigee/tests/swarm-consumers/) | Test resources: one API product, one developer, and the developer apps `planner-agent` and `worker-agent`. |

The folder `src/main/apigee` follows the [structure of an Apigee workspace](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-workspace) (`apiproxies`, `environments`, `tests`). The file names inside `environments` and `tests` are fixed by that structure. The developer entry uses a placeholder address in the reserved domain `example.com`, because the developer resource requires an email field.

## Prerequisites

- The lab cluster is running and the steered route answers on the gateway host port of the lab (Module 3 of the [workshop](../workshop.md)). With the default settings, the cluster is `agentic-steering` and the gateway answers on `http://127.0.0.1:18080`.
- The upstream port of the API proxy matches the gateway host port of the lab. The default upstream port is `18080`. For a lab created with `GATEWAY_HOST_PORT` set (see "Default Cluster and Measured Cluster" in the [main README](../README.md)), the API proxy has to be deployed with `UPSTREAM_PORT="${GATEWAY_HOST_PORT:-18080}" ./apigee/scripts/deploy.sh`.
- `docker`, `curl`, and `python3` (standard library only) are installed.
- The Docker daemon can give the emulator container enough memory. The [Apigee release notes](https://docs.cloud.google.com/apigee/docs/release-notes) for emulator version 2.0.4 state that the container "needs at least 3.5 GB of memory". On the test workstation, `docker stats` reported about 1.5 GiB shortly after start.
- Internet access is needed to pull the image `gcr.io/apigee-release/hybrid/apigee-emulator:2.0.4` (about 1.2 GB). The scripts pin this tag together with its digest. After the pull, the scripts contact only `127.0.0.1`, and the emulator contacts the gateway port on the workstation.

## Run the Demo

All commands are run from the repository root.

### Step 1: Start the Emulator

```bash
./apigee/scripts/start.sh
```

The first start took about 40 seconds on the test workstation. Expected output:

```text
[apigee] Starting apigee-emulator-onesummit from gcr.io/apigee-release/hybrid/apigee-emulator:2.0.4@sha256:42bbf1f1f66e78d0afb97e8eb0cbb4966053f2ea1a62bc0758bcb5766bc36993
[apigee] Waiting for the emulator (the first start takes about 40 seconds)...
[apigee] Emulator is ready.
[apigee]   Control port: http://127.0.0.1:19080
[apigee]   Traffic port: http://127.0.0.1:19998
[apigee] Next step: ./apigee/scripts/deploy.sh
```

### Step 2: Deploy the API Proxy and the Test Resources

```bash
./apigee/scripts/deploy.sh
```

The command above uses the default upstream port `18080`. For a lab created with `GATEWAY_HOST_PORT` set, the following command passes the gateway host port of that lab instead:

```bash
UPSTREAM_PORT="${GATEWAY_HOST_PORT:-18080}" ./apigee/scripts/deploy.sh
```

Expected output with the default settings (the revision number increases with every deployment, and the `Upstream` line shows the port given in `UPSTREAM_PORT`):

```text
[apigee] Reset the emulator: HTTP 201
[apigee] Deploy environment 'local': HTTP 200 { "revision" : "2"}
[apigee] Export test resources 'swarm-consumers': HTTP 200
[apigee] Deployed API proxies: [{"application":"swarm-inference","name":"default","basePath":"v1","proxyUID":"2"}]
[apigee] Upstream: http://host.docker.internal:18080 with Host header steered.swarm.local
[apigee] Request quota of the API product: 30 per minute per consumer app
[apigee] API proxy base URL: http://127.0.0.1:19998/v1
[apigee] Next step: ./apigee/scripts/demo.sh
```

The emulator generates a new API key for each developer app on every deployment. The keys are not written to any file. `demo.sh` reads them from the control port of the emulator.

### Step 3: Run the Demonstration Requests

```bash
./apigee/scripts/demo.sh
```

Output observed on the test workstation (the replica name and the token counts vary between runs):

```text
=== 1. Allowed request: consumer app planner-agent with a valid API key ===
$ curl -X POST http://127.0.0.1:19998/v1/chat/completions -H 'x-api-key: <API key of planner-agent>' -d '{"model":"Qwen/Qwen2.5-7B-Instruct","messages":[{"role":"user","content":"Plan the next step"}],"max_tokens":8}'
HTTP 200
  x-apigee-consumer-app:       planner-agent    consumer app that Apigee resolved from the API key
  x-apigee-prompt-tokens:      4                prompt tokens that Apigee counted (PromptTokenLimit)
  x-apigee-request-quota:      1/30             requests used/allowed per minute (Quota)
  x-apigee-llm-token-quota:    11/60            tokens used/allowed per minute (LLMTokenQuota)
  server:                      istio-envoy      shared Envoy gateway (Kubernetes Gateway API)
  x-went-into-resp-headers:    true             set by the llm-d Endpoint Picker
  x-inference-pod:             vllm-sim-0       model replica that served the request
  usage: prompt_tokens=9 completion_tokens=2 total_tokens=11

=== 2. Request without an API key: rejected by Apigee ===
$ curl -X POST http://127.0.0.1:19998/v1/chat/completions -d '{"model":"Qwen/Qwen2.5-7B-Instruct","messages":[{"role":"user","content":"Plan the next step"}],"max_tokens":8}'
HTTP 401
  fault: steps.oauth.v2.FailedToResolveAPIKey (Failed to resolve API Key variable request.header.x-api-key)
  x-inference-pod:             -                no model replica was involved

=== 3. Token budget per consumer app: planner-agent keeps sending requests ===
request  2  HTTP 200  replica=vllm-sim-0   tokens used/allowed per minute=21/60
request  3  HTTP 200  replica=vllm-sim-0   tokens used/allowed per minute=31/60
request  4  HTTP 200  replica=vllm-sim-0   tokens used/allowed per minute=47/60
request  5  HTTP 200  replica=vllm-sim-0   tokens used/allowed per minute=57/60
request  6  HTTP 200  replica=vllm-sim-0   tokens used/allowed per minute=68/60
request  7  HTTP 429
  fault: policies.llmtokenquota.LLMTokenQuotaViolation (Rate limit LLM Token quota violation. Quota limit exceeded. Identifier : planner-agent)
  x-inference-pod:             -                no model replica was involved

The budget is per consumer app. The consumer app worker-agent is still served:
worker-agent  HTTP 200  replica=vllm-sim-0   tokens used/allowed per minute=13/60

All steps behaved as expected.
```

The output shows the following:

- **Step 1:** The response carries `x-went-into-resp-headers: true`, the header that the llm-d EPP adds on the steered route (see Module 3 of the workshop), and `x-inference-pod` names the replica. The request therefore traveled from Apigee through the gateway and the EPP to a model replica.
- **Step 2:** Apigee answers with HTTP `401`. The response carries no gateway header and no replica header.
- **Step 3:** The token budget is counted from the `usage.total_tokens` field of each model response. The budget is checked when a request arrives and is increased when the response returns, so the last accepted response can take the counter above the limit (`68/60` in this run). The next request of the same consumer app is rejected with HTTP `429`. The consumer app `worker-agent` has its own counter and is still served.

`demo.sh` exits with a non-zero status when a step does not behave as described. When a previous run has already used the token budget of the current minute, the script waits for the next quota interval before Step 1.

### Optional Step: Prompt Token Rate

```bash
./apigee/scripts/demo.sh --prompt-limit
```

This adds one request with a single prompt of about 3,000 characters. Observed output of the additional step:

```text
=== 4. Prompt token rate: worker-agent sends one oversized prompt ===
$ curl -X POST http://127.0.0.1:19998/v1/chat/completions -H 'x-api-key: <API key of worker-agent>' -d '{... one prompt of 3039 characters ...}'
HTTP 429
  fault: policies.prompttokenlimit.PromptTokenLimitViolation (Prompt Token Limit Violation. Allowed rate : MessageRate{messagesPerPeriod=1000, periodInMicroseconds=60000000, maxBurstMessageCount=100.0})
  x-inference-pod:             -                no model replica was involved
```

> [!NOTE]
> **Emulator Behavior:** This step shows emulator behavior, and the timing differs from the documented production behavior. The policy sets `UseEffectiveCount` to `true`, which the [policy reference](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/prompt-token-limit-policy) describes as a sliding window that allows a burst up to the configured rate. The emulator instead reported a burst allowance of one tenth of the per-minute rate (`maxBurstMessageCount=100.0` for `1000pm`, and `4.0` for `40pm` in an earlier test) and rejected the single oversized prompt at once. The step is therefore optional and is not part of the default run.

### Step 4: Stop the Emulator

```bash
./apigee/scripts/stop.sh
```

Expected output:

```text
[apigee] Removing container apigee-emulator-onesummit
[apigee] Removed. The image stays in the local Docker image store.
```

All four scripts are idempotent. `start.sh` leaves a running container as it is, `deploy.sh` resets the emulator before every deployment, and `stop.sh` succeeds when the container is absent.

### Manual Requests

The following commands send a single request by hand. The first command reads the generated API key of `planner-agent` from the control port:

```bash
PLANNER_KEY="$(curl -s http://127.0.0.1:19080/v1/emulator/test/developerapps \
  | python3 -c 'import json,sys; print(next(a["credentials"][0]["consumerKey"] for a in json.load(sys.stdin) if a["name"]=="planner-agent"))')"

curl -sS -i -X POST http://127.0.0.1:19998/v1/chat/completions \
  -H "x-api-key: ${PLANNER_KEY}" \
  -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-7B-Instruct","messages":[{"role":"user","content":"Plan the next step"}],"max_tokens":8}'
```

## Configuration

Every setting has a default in [`scripts/lib.sh`](scripts/lib.sh) and can be overridden through an environment variable. `deploy.sh` applies the upstream settings to a temporary copy of the workspace, so the repository files stay unchanged.

| Variable | Default | Meaning |
| :-- | :-- | :-- |
| `UPSTREAM_HOST` | `host.docker.internal` | Host of the gateway, as seen from inside the emulator container. |
| `UPSTREAM_PORT` | `18080` | Host port of the gateway of the lab cluster. It has to equal `GATEWAY_HOST_PORT` of the lab scripts. |
| `UPSTREAM_HOST_HEADER` | `steered.swarm.local` | `Host` header sent to the gateway. It selects the `HTTPRoute`. |
| `REQUEST_QUOTA_PER_MINUTE` | `30` | Request quota of the API product, per consumer app. |
| `APIGEE_CONTROL_PORT` | `19080` | Host port of the emulator control port (`8080` in the container). |
| `APIGEE_TRAFFIC_PORT` | `19998` | Host port of the emulator traffic port (`8998` in the container). |
| `APIGEE_EMULATOR_IMAGE` | tag `2.0.4` with digest | Emulator image. |
| `APIGEE_EMULATOR_NAME` | `apigee-emulator-onesummit` | Name of the container. |

The default upstream port is `18080`, which is the default gateway host port of the lab. For a lab created with `GATEWAY_HOST_PORT` set, the following command deploys the API proxy with the gateway host port of that lab. It falls back to `18080` when the variable is not set:

```bash
UPSTREAM_PORT="${GATEWAY_HOST_PORT:-18080}" ./apigee/scripts/deploy.sh
```

Two variations were tested:

- `UPSTREAM_HOST_HEADER=static.swarm.local ./apigee/scripts/deploy.sh` points the API proxy at the default Envoy load balancing route. The response then carried no `x-went-into-resp-headers` header.
- `REQUEST_QUOTA_PER_MINUTE=2 ./apigee/scripts/deploy.sh` lowers the request quota. The third request of one consumer app within a minute was rejected with HTTP `429` and the fault code `policies.ratelimit.QuotaViolation`.

The token budget and the prompt token rate are set in `llm-token-quota-enforce.xml`, `llm-token-quota-count.xml`, and `prompt-token-limit.xml`.

## Limitations and Untested Areas

This section outlines what the demo does not show.

- **Emulator Instead of an Apigee Runtime:** The demo ran only on Apigee Emulator 2.0.4. It did not run on Apigee in Google Cloud or on Apigee hybrid. For the two LLM policies, the policy references state: "This policy is supported on Apigee, and on Apigee hybrid version 1.16.1 and later."
- **No Published Policy List for the Emulator:** The public documentation that was read for this demo contains no list of the policies that the emulator supports. VerifyAPIKey, Quota, PromptTokenLimit, LLMTokenQuota, and AssignMessage were observed to deploy and execute in version 2.0.4. Other policies, including SpikeArrest, were not tested.
- **Deployment Interface:** The public documentation describes deployment to the emulator only through the Cloud Code extension for Visual Studio Code ([Deploy an environment](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/deploy-environment)). The scripts instead send the same workspace content to HTTP endpoints on the control port (`/v1/emulator/deploy`, `/v1/emulator/setup/tests`, `/v1/emulator/reset`, `/v1/emulator/test/developerapps`). These endpoints are not described in the public documentation. They were observed to work with version 2.0.4 and can change in another version, which is one reason the image is pinned.
- **Rate Limiting Behavior:** The rate limiting behavior of the emulator differs from the documented production behavior. The note in the optional step describes the difference for PromptTokenLimit. The demo ran a single emulator container, so distributed counting across several runtime instances was not exercised.
- **Streaming Responses:** The API proxy does not handle streaming responses. A request with `"stream": true` returned HTTP `500` with the fault code `policies.llmtokenquota.FailedToResolveModelName`. The counting policy is configured to read the model name and the token usage from a complete JavaScript Object Notation (JSON) response body. The policy reference describes an `EventFlow` configuration for Server-Sent Events (SSE). It was not built or tested here.
- **Policies That Need Google Cloud Services:** The policies that depend on Google Cloud services were not used. The semantic cache policies use the Vertex AI text embeddings API and Vector Search ([SemanticCacheLookup](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/semantic-cache-lookup-policy)), and the prompt sanitization policies use Model Armor ([SanitizeUserPrompt](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/sanitize-user-prompt-policy)). Both require a Google Cloud project, which this demo excludes.
- **No Latency Measurement:** The extra hop through Apigee was not benchmarked. The measurements in the main README do not include it.
- **Plain HTTP on the Loopback Interface:** The demo uses no Transport Layer Security (TLS), and the API key travels in clear text between the client and the emulator on `127.0.0.1`.
- **Emulator-Specific Output:** The emulator adds diagnostic `X-Apigee-*` response headers, and its log shows `SEVERE` lines about a missing table named `api_security_actions_contract_ref`. Neither affected the requests of the demo.
- **Operation Without Internet Access:** Operation without internet access was only partly checked. On a Docker network without external connectivity, the emulator started and its control port answered. A deployment and the demonstration requests were not repeated in that setup. With `--network none`, the container exited because its embedded Cassandra did not start.
- **Usage Terms:** No statement about terms for showing the emulator image in a public presentation was found in the documentation that was read. The documentation describes the image as "provided publicly to developers to deploy and test API proxies in a local development environment".

## Production Path (Not Run in This Lab)

In a real deployment, the same API proxy bundle would run on an Apigee runtime instead of the emulator. For Apigee hybrid, the documentation describes a customer-managed runtime plane of containerized services in a Kubernetes cluster and states that "All API traffic passes through and is processed within the runtime plane" ([What is Apigee hybrid?](https://docs.cloud.google.com/apigee/docs/hybrid/latest/what-is-hybrid)). The target of the API proxy would then be the internal address of the inference gateway. None of this was installed or measured for this lab.

## Takeaways

- **Two Separate Layers:** An Apigee API proxy and the model-aware gateway work as two separate layers. The API proxy needed only the address of the gateway and the `Host` header of the route, and the gateway configuration stayed unchanged.
- **Enforcement Before the Cluster:** In the emulator, API key verification, a request quota per consumer app, and an LLM token budget per consumer app were enforced before a request reached the cluster.
- **Independent Decisions:** The token budget was counted from the usage that the model replica reported, so a limit in tokens and the choice of the replica by queue depth and KV-cache usage are independent decisions.
- **Scope of the Evidence:** The emulator is suitable for showing the request path and the policy behavior on one workstation. It is not evidence for production behavior, latency, or scale.
