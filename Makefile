.PHONY: test demo package upload deploy-app
test:
	python -m pytest -q tests
demo:
	python -m agent.model
package:
	@echo "TODO (Mazen): build service zip"
upload:
	@echo "TODO (Mazen): upload zip to S3"
deploy-app:
	@echo "TODO (Mazen): upload zip and refresh instances"
