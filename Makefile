.PHONY: install dev-ui run-cli test eval eval-live lint typecheck hitl-demo tf-init tf-plan tf-apply deploy-cloud-run deploy-agent-engine

install:
	python3 -m pip install -e ".[dev]"

dev-ui:
	adk web .

run-cli:
	adk run travel_concierge

test:
	pytest -m "not live_eval" -v

eval:
	python3 scripts/run_eval.py

eval-live:
	adk eval travel_concierge evals/travel_concierge.evalset.json \
		--config_file_path=evals/test_config.json \
		--print_detailed_results

hitl-demo:
	python3 scripts/run_hitl_demo.py

lint:
	ruff check travel_concierge tests scripts

typecheck:
	mypy travel_concierge

tf-init:
	terraform -chdir=infra/terraform init

tf-plan:
	terraform -chdir=infra/terraform plan

tf-apply:
	terraform -chdir=infra/terraform apply

deploy-cloud-run:
	bash scripts/deploy.sh cloud_run

deploy-agent-engine:
	bash scripts/deploy.sh agent_engine
