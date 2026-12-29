.PHONY: up test down kind kind-test kind-down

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
