#!/usr/bin/env bash
# Runs the demonstration requests through the Apigee Emulator:
#   1. An allowed request reaches a model replica through the steered route.
#   2. A request without an API key is rejected by Apigee.
#   3. A consumer app that has used its token budget is rejected by Apigee,
#      while a second consumer app is still served.
#   4. (Only with --prompt-limit) A prompt that exceeds the prompt token rate
#      is rejected by Apigee.
#
# The script only sends requests. It exits with a non-zero status when a step
# does not behave as expected, so it also serves as a check before a talk.
set -euo pipefail

# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

require_tools curl python3

MODEL="${MODEL:-Qwen/Qwen2.5-7B-Instruct}"
MAX_TOKENS="${MAX_TOKENS:-8}"
WITH_PROMPT_LIMIT="false"

for argument in "$@"; do
  case "${argument}" in
    --prompt-limit) WITH_PROMPT_LIMIT="true" ;;
    -h|--help)
      sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "Unknown argument: ${argument}" ;;
  esac
done

emulator_ready || die "The emulator does not answer on ${CONTROL_URL}. Run ./apigee/scripts/start.sh and ./apigee/scripts/deploy.sh first."

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "${WORK_DIR}"' EXIT

# Prints the API key that the emulator generated for the given developer app.
api_key_of() {
  curl -sS -m 10 "${CONTROL_URL}/v1/emulator/test/developerapps" \
    | APP_NAME="$1" python3 -c '
import json, os, sys
text = sys.stdin.read().strip()
apps = json.loads(text) if text else []
for app in apps:
    if app.get("name") == os.environ["APP_NAME"]:
        print(app["credentials"][0]["consumerKey"])
        break
'
}

PLANNER_KEY="$(api_key_of planner-agent)"
WORKER_KEY="$(api_key_of worker-agent)"
[[ -n "${PLANNER_KEY}" && -n "${WORKER_KEY}" ]] \
  || die "The developer apps are not present in the emulator. Run ./apigee/scripts/deploy.sh first."

STATUS=""

# Sends one chat completion request through the API proxy.
# Arguments: API key (may be empty), prompt.
# Result: STATUS, ${WORK_DIR}/headers, and ${WORK_DIR}/body.
call() {
  local key="$1" prompt="$2"
  PROMPT="${prompt}" MODEL="${MODEL}" MAX_TOKENS="${MAX_TOKENS}" python3 -c '
import json, os
print(json.dumps({
    "model": os.environ["MODEL"],
    "messages": [{"role": "user", "content": os.environ["PROMPT"]}],
    "max_tokens": int(os.environ["MAX_TOKENS"]),
}))' > "${WORK_DIR}/request.json"
  local args=(-sS -m 120 -D "${WORK_DIR}/headers" -o "${WORK_DIR}/body" -w '%{http_code}'
    -X POST "${TRAFFIC_URL}/v1/chat/completions"
    -H 'Content-Type: application/json'
    --data-binary "@${WORK_DIR}/request.json")
  if [[ -n "${key}" ]]; then
    args+=(-H "x-api-key: ${key}")
  fi
  STATUS="$(curl "${args[@]}")"
}

# Prints the value of a response header of the last call, or "-" when it is absent.
header() {
  local value
  value="$(tr -d '\r' < "${WORK_DIR}/headers" \
    | awk -v name="$1" 'BEGIN { name = tolower(name) ":" } tolower($1) == name { $1 = ""; sub(/^ /, ""); print; exit }')"
  printf '%s' "${value:--}"
}

# Prints a one-line summary of the response body of the last call.
body_summary() {
  python3 -c '
import json, sys
try:
    body = json.load(open(sys.argv[1]))
except Exception:
    print("(no JSON body)")
    sys.exit(0)
if "fault" in body:
    fault = body["fault"]
    print("fault: " + fault.get("detail", {}).get("errorcode", "?") + " (" + fault.get("faultstring", "") + ")")
elif "usage" in body:
    usage = body["usage"]
    print("usage: prompt_tokens=%s completion_tokens=%s total_tokens=%s" % (
        usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("total_tokens")))
else:
    print(json.dumps(body)[:200])
' "${WORK_DIR}/body"
}

title() {
  printf '\n=== %s ===\n' "$*"
}

show_command() {
  local key_label="$1" prompt="$2"
  local key_part=""
  if [[ -n "${key_label}" ]]; then
    key_part=" -H 'x-api-key: <API key of ${key_label}>'"
  fi
  printf "$ curl -X POST %s/v1/chat/completions%s -d '{\"model\":\"%s\",\"messages\":[{\"role\":\"user\",\"content\":\"%s\"}],\"max_tokens\":%s}'\n" \
    "${TRAFFIC_URL}" "${key_part}" "${MODEL}" "${prompt}" "${MAX_TOKENS}"
}

show_allowed_response() {
  printf 'HTTP %s\n' "${STATUS}"
  printf '  %-28s %-16s %s\n' "x-apigee-consumer-app:" "$(header x-apigee-consumer-app)" "consumer app that Apigee resolved from the API key"
  printf '  %-28s %-16s %s\n' "x-apigee-prompt-tokens:" "$(header x-apigee-prompt-tokens)" "prompt tokens that Apigee counted (PromptTokenLimit)"
  printf '  %-28s %-16s %s\n' "x-apigee-request-quota:" "$(header x-apigee-request-quota)" "requests used/allowed per minute (Quota)"
  printf '  %-28s %-16s %s\n' "x-apigee-llm-token-quota:" "$(header x-apigee-llm-token-quota)" "tokens used/allowed per minute (LLMTokenQuota)"
  printf '  %-28s %-16s %s\n' "server:" "$(header server)" "shared Envoy gateway (Kubernetes Gateway API)"
  printf '  %-28s %-16s %s\n' "x-went-into-resp-headers:" "$(header x-went-into-resp-headers)" "set by the llm-d Endpoint Picker"
  printf '  %-28s %-16s %s\n' "x-inference-pod:" "$(header x-inference-pod)" "model replica that served the request"
  printf '  %s\n' "$(body_summary)"
}

show_rejected_response() {
  printf 'HTTP %s\n' "${STATUS}"
  printf '  %s\n' "$(body_summary)"
  printf '  %-28s %-16s %s\n' "x-inference-pod:" "$(header x-inference-pod)" "no model replica was involved"
}

expect_status() {
  local expected="$1" step="$2"
  if [[ "${STATUS}" != "${expected}" ]]; then
    cat "${WORK_DIR}/body" >&2 || true
    die "${step}: expected HTTP ${expected} but received HTTP ${STATUS}."
  fi
}

expect_fault() {
  local expected="$1" step="$2"
  grep -q "${expected}" "${WORK_DIR}/body" || die "${step}: expected fault code ${expected} in the response body."
}

SHORT_PROMPT="Plan the next step"

# ---------------------------------------------------------------------------
title "1. Allowed request: consumer app planner-agent with a valid API key"
show_command "planner-agent" "${SHORT_PROMPT}"
call "${PLANNER_KEY}" "${SHORT_PROMPT}"
# A previous run may have used the token budget of this minute. Wait for the
# next interval instead of failing.
waited=0
while [[ "${STATUS}" == "429" ]] && (( waited < 150 )); do
  if (( waited == 0 )); then
    log "A previous run used the token budget of planner-agent. Waiting for the next quota interval (up to 150 seconds)..."
  fi
  sleep 5
  waited=$(( waited + 5 ))
  call "${PLANNER_KEY}" "${SHORT_PROMPT}"
done
expect_status 200 "Step 1"
[[ "$(header x-went-into-resp-headers)" == "true" ]] \
  || log "NOTE: the response does not carry x-went-into-resp-headers. The upstream is not the steered route."
show_allowed_response

# ---------------------------------------------------------------------------
title "2. Request without an API key: rejected by Apigee"
show_command "" "${SHORT_PROMPT}"
call "" "${SHORT_PROMPT}"
expect_status 401 "Step 2"
show_rejected_response

# ---------------------------------------------------------------------------
title "3. Token budget per consumer app: planner-agent keeps sending requests"
rejected="false"
for attempt in $(seq 2 15); do
  call "${PLANNER_KEY}" "${SHORT_PROMPT}"
  if [[ "${STATUS}" == "200" ]]; then
    printf 'request %2d  HTTP 200  replica=%-12s tokens used/allowed per minute=%s\n' \
      "${attempt}" "$(header x-inference-pod)" "$(header x-apigee-llm-token-quota)"
  else
    printf 'request %2d  ' "${attempt}"
    expect_status 429 "Step 3"
    expect_fault "LLMTokenQuotaViolation" "Step 3"
    show_rejected_response
    rejected="true"
    break
  fi
done
[[ "${rejected}" == "true" ]] || die "Step 3: the token budget did not trigger within 15 requests."

printf '\nThe budget is per consumer app. The consumer app worker-agent is still served:\n'
call "${WORKER_KEY}" "${SHORT_PROMPT}"
expect_status 200 "Step 3 (worker-agent)"
printf 'worker-agent  HTTP 200  replica=%-12s tokens used/allowed per minute=%s\n' \
  "$(header x-inference-pod)" "$(header x-apigee-llm-token-quota)"

# ---------------------------------------------------------------------------
if [[ "${WITH_PROMPT_LIMIT}" == "true" ]]; then
  title "4. Prompt token rate: worker-agent sends one oversized prompt"
  LONG_PROMPT="$(python3 -c 'print(" ".join(["Summarize the rollout plan and list every risk for each agent in the swarm."] * 40))')"
  printf "$ curl -X POST %s/v1/chat/completions -H 'x-api-key: <API key of worker-agent>' -d '{... one prompt of %s characters ...}'\n" \
    "${TRAFFIC_URL}" "${#LONG_PROMPT}"
  call "${WORKER_KEY}" "${LONG_PROMPT}"
  expect_status 429 "Step 4"
  expect_fault "PromptTokenLimitViolation" "Step 4"
  show_rejected_response
fi

printf '\nAll steps behaved as expected.\n'
