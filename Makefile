.PHONY: up test down kind kind-test kind-down mcp-install mcp-test mcp-inspect mcp-http ask eval doctor

# Sensor, Pushgateway, Prometheus and Grafana in Docker
up:
	docker compose up -d --build sensor pushgateway prometheus grafana

# One pytest run; results go to Pushgateway and results/junit.xml
test:
	docker compose run --rm tests

down:
	docker compose down

# The same stack on a local Kubernetes cluster (kind)
kind:
	kind create cluster --name ros2-bench || true
	docker build -t ros2-test-bench:local .
	kind load docker-image ros2-test-bench:local --name ros2-bench
	kubectl apply -k k8s

kind-test:
	kubectl -n ros2-test-bench delete job ros2-tests --ignore-not-found
	kubectl apply -k k8s
	kubectl -n ros2-test-bench wait --for=condition=complete job/ros2-tests --timeout=300s || true
	kubectl -n ros2-test-bench logs job/ros2-tests

kind-down:
	kind delete cluster --name ros2-bench

# MCP server: lets Claude read test results and metrics
# The MCP SDK needs Python 3.11+, and plain python3 on a Mac is often older,
# so take the first interpreter that is new enough
mcp-install:
	@for p in python3 python3.14 python3.13 python3.12 python3.11; do \
	  if $$p -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then \
	    echo "using $$p"; exec $$p -m venv --clear .venv; \
	  fi; \
	done; echo "Python 3.11 or newer is required" >&2; exit 1
	.venv/bin/pip install -r mcp_server/requirements.txt

mcp-test:
	.venv/bin/python -m pytest mcp_server/tests analyst/tests agent/tests -q

# Opens the MCP Inspector in the browser to call tools by hand (needs Node.js)
mcp-inspect:
	npx @modelcontextprotocol/inspector .venv/bin/python -m mcp_server

# Remote mode; needs BENCH_API_KEY, see mcp_server/__main__.py
mcp-http:
	.venv/bin/python -m mcp_server --http

# Ask Claude about the last run through the API; needs ANTHROPIC_API_KEY
ask:
	.venv/bin/python -m analyst ask "$(or $(Q),How did the last run go?)"

# Score the failure classifier on the golden set; needs ANTHROPIC_API_KEY
eval:
	.venv/bin/python -m analyst eval

# The bench doctor agent (Claude Agent SDK); needs the Claude Code CLI and a key or login
doctor:
	.venv/bin/python -m agent
