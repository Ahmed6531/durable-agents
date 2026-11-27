.PHONY: test demo run package package-tools upload deploy-app
test:
	python -m pytest -q tests
demo:
	python -m agent.model
# Service on localhost:8000 (local queue + in-memory store unless QUEUE_URL is set)
run:
	python -m uvicorn service.app:app --port 8000
# One reproducible zip per commit: build/app-<git sha>.zip (runtime code only)
package:
	python -m scripts.package
# Payment tool Lambdas: build/tools.zip (tools/ + state/), deployed by infra/lambdas.tf
package-tools:
	python -m scripts.package tools
# Same zip to every region's bucket, never overwrites a version.
# Needs ARTIFACT_BUCKETS=us-east-1=<bucket A>,us-west-2=<bucket B> and AWS_PROFILE=durable
upload:
	python -m scripts.upload
deploy-app:
	python -m scripts.deploy_app

# Offline T53 comparisons; repeat INPUT_ARGS for additional portable evidence manifests.
.PHONY: results
RESULTS_OUTPUT ?= results/t53-preliminary
INPUT_ARGS ?= --input docs/t53-evidence
results:
	python -m experiments.aggregate $(INPUT_ARGS) --output $(RESULTS_OUTPUT)
