.PHONY: setup cleanup check-ebpf demo bench report slides slides-build lint help \
	swarm-client demo-incluster demo-incluster-deadline bench-incluster check-ebpf-incluster \
	context-window bench-context-window

help:
	@echo "Targets:"
	@echo "  make setup        Create kind cluster with Cilium, Gateway API, Istio Envoy, and llm-d EPP"
	@echo "  make check-ebpf   Verify Cilium kubeProxyReplacement, socketLB, and Hubble flows"
	@echo "  make demo         Run live multi-agent saturation and dynamic steering comparison"
	@echo "  make bench        Run 3-round interleaved steering and overhead benchmark"
	@echo "  make swarm-client            Deploy the in-cluster swarm client Pod and the deadline routes"
	@echo "  make demo-incluster          Live demo with the swarm client inside the cluster"
	@echo "  make demo-incluster-deadline Same, through the deadline routes (prints HTTP status counts)"
	@echo "  make bench-incluster         3-round benchmark with the swarm client inside the cluster"
	@echo "  make check-ebpf-incluster    Socket-LB and Hubble evidence for the swarm client's connections"
	@echo "  make context-window          Deploy the optional context-window pool, Endpoint Picker and routes"
	@echo "  make bench-context-window    Run the context-window scenario from the swarm client Pod"
	@echo "  make report       Regenerate results/report.html from stored benchmark data"
	@echo "  make slides-build Rebuild slides/index.html (and slides/index.local.html if logo present)"
	@echo "  make slides       Serve interactive slide deck on http://127.0.0.1:8788"
	@echo "  make lint         Run shell, Python, YAML, and secret hygiene checks"
	@echo "  make cleanup      Delete the agentic-steering kind cluster"

setup:
	./setup.sh

cleanup:
	./cleanup.sh

check-ebpf:
	./demo/check-ebpf.sh

demo:
	./demo/show-steering.sh

bench:
	./demo/bench-all.sh

swarm-client:
	./scripts/deploy-swarm-client.sh

demo-incluster:
	./demo/show-steering-incluster.sh

demo-incluster-deadline:
	./demo/show-steering-incluster.sh --deadline

bench-incluster:
	./demo/bench-incluster.sh

check-ebpf-incluster:
	./demo/check-ebpf-incluster.sh

context-window:
	./scripts/deploy-context-window.sh

bench-context-window:
	./demo/bench-context-window.sh

report:
	python3 ./demo/report.py --in results/baseline --out results/report.html

slides-build:
	python3 ./slides/build.py

slides:
	python3 ./slides/serve.py --port 8788

lint:
	./scripts/lint.sh
