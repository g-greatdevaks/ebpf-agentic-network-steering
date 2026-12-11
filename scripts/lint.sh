#!/usr/bin/env bash
# Repository lint, syntax, and hygiene checks.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

echo "==> Checking shell script syntax (bash -n)"
while IFS= read -r -d '' f; do
  bash -n "${f}"
done < <(find . -maxdepth 3 -name '*.sh' -not -path './.git/*' -print0)

if command -v shellcheck >/dev/null 2>&1; then
  echo "==> Running shellcheck"
  while IFS= read -r -d '' f; do
    shellcheck -x "${f}"
  done < <(find . -maxdepth 3 -name '*.sh' -not -path './.git/*' -print0)
else
  echo "==> shellcheck not installed; skipped (bash -n passed)"
fi

echo "==> Checking Python syntax (py_compile)"
while IFS= read -r -d '' f; do
  python3 -m py_compile "${f}"
done < <(find . -maxdepth 4 -name '*.py' -not -path './.git/*' -print0)

echo "==> Checking YAML validity"
python3 - <<'PY'
import glob, sys
try:
    import yaml
except ImportError:
    print("PyYAML not installed; skipping YAML parse check")
    sys.exit(0)
for path in sorted(glob.glob("cluster/*.yaml") + glob.glob("manifests/**/*.yaml", recursive=True)):
    with open(path, encoding="utf-8") as fh:
        list(yaml.safe_load_all(fh))
print("YAML validation passed.")
PY

echo "==> Checking JSON validity"
python3 - <<'PY'
import glob, json
for path in sorted(glob.glob(".devcontainer/*.json") + glob.glob("slides/*.json") + glob.glob("results/**/*.json", recursive=True)):
    with open(path, encoding="utf-8") as fh:
        json.load(fh)
print("JSON validation passed.")
PY

echo "==> Checking for accidental internal strings or secrets"
if grep -rnE '(rodete|@google\.com|corp\.google\.com|AIzaSy[0-9A-Za-z_-]{33}|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY)' \
  --exclude-dir=.git --exclude='lint.sh' . >/dev/null 2>&1; then
  echo "[FAIL] Potentially sensitive or internal string found:"
  grep -rnE '(rodete|@google\.com|corp\.google\.com|AIzaSy[0-9A-Za-z_-]{33}|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY)' \
    --exclude-dir=.git --exclude='lint.sh' .
  exit 1
fi

echo "All lint checks passed."
