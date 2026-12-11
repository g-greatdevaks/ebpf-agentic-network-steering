# Contributing

This guide outlines how to propose a change to this repository, which contains the code and lab material for the talk titled "eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms".

## 📏 Contribution Standards

- **Idempotency:** Every shell script and Kubernetes manifest must be safe to run again without destructive side effects.
- **Pinned Releases:** Every container image tag, Helm chart version, and Custom Resource Definition (CRD) manifest release must be pinned explicitly. Mutable tags such as `latest` or `main` must be avoided.
- **Verification:** Run `./scripts/lint.sh` before opening a pull request, and validate the Kubernetes manifests against a live `kind` cluster created with `./setup.sh`.
- **Synthetic Data Only:** All prompts, payloads, and benchmark fixtures must be synthetic. Credentials, private keys, tokens, and internal hostnames must never be committed.
- **License:** All contributions are licensed under the Apache License 2.0. Refer to [LICENSE](LICENSE).

## 🤝 Conduct

Contributors are expected to keep discussions professional and respectful.
