PYTHON ?= python3
BENCHMARK_BOOTSTRAP := .benchmark-tools
BENCHMARK_UV := $(BENCHMARK_BOOTSTRAP)/bin/uv

.PHONY: accountability-contract-verify benchmark-bootstrap benchmark-live benchmark-reproduce canary-readiness-verify context-economics-verify dataset-verify evidence-reconciliation-verify external-reproduce final-evidence-verify hardening-dataset-verify hardening-policy-verify operational-drill-verify paired-analysis-verify paired-live-development paired-live-held-out paired-promotion-verify paired-reproduce reproduction-contract-verify successor-development-verify successor-live-development successor-live-sealed successor-reproduce successor-sealed-capture successor-sealed-verify

accountability-contract-verify:
	$(PYTHON) -m benchmarks.accountability.contract --check

hardening-dataset-verify:
	$(PYTHON) -m benchmarks.accountability.hardening --check

hardening-policy-verify:
	PYTHONPATH=src $(PYTHON) -m benchmarks.accountability.policy_eval --check

context-economics-verify:
	PYTHONPATH=src $(PYTHON) -m benchmarks.accountability.context_economics --check

successor-reproduce:
	PYTHONPATH=src $(PYTHON) -m benchmarks.successor.reproduce --check

successor-live-development: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.successor.live --split development

successor-development-verify:
	PYTHONPATH=src $(PYTHON) -m benchmarks.successor.development --check

successor-live-sealed: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.successor.live --split sealed_final

successor-sealed-capture:
	PYTHONPATH=src $(PYTHON) -m benchmarks.successor.sealed_capture \
		--capture benchmarks/successor/scratch/gemini-sealed_final-capture.json

successor-sealed-verify:
	PYTHONPATH=src $(PYTHON) -m benchmarks.successor.sealed_capture --check
	PYTHONPATH=src $(PYTHON) -m benchmarks.successor.sealed_score --check

final-evidence-verify:
	PYTHONPATH=src $(PYTHON) -m benchmarks.accountability.final_gate --check

evidence-reconciliation-verify:
	$(PYTHON) -m benchmarks.accountability.reconciliation --check

operational-drill-verify:
	PYTHONPATH=src $(PYTHON) -m benchmarks.accountability.operational_drill --check

reproduction-contract-verify:
	$(PYTHON) scripts/reproduction_contract.py --check

canary-readiness-verify:
	PYTHONPATH=src $(PYTHON) -m benchmarks.accountability.canary_readiness --check

benchmark-bootstrap:
	$(PYTHON) -m venv $(BENCHMARK_BOOTSTRAP)
	$(BENCHMARK_BOOTSTRAP)/bin/python -m pip install --disable-pip-version-check --no-deps \
		--require-hashes --requirement benchmarks/market/uv-requirements.txt

benchmark-reproduce: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python benchmarks/market/reproduce.py --check
	@set -eu; locked_requirements=$$(mktemp /tmp/agent-memory-market-lock.XXXXXX); \
		trap 'rm -f "$$locked_requirements"' EXIT; \
		$(BENCHMARK_UV) export --project benchmarks/market --frozen --no-emit-project \
			--no-emit-local --output-file "$$locked_requirements" >/dev/null; \
		benchmarks/market/.venv/bin/pip-audit --strict --require-hashes \
			--requirement "$$locked_requirements"

benchmark-live: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.market.live

dataset-verify:
	$(PYTHON) -m benchmarks.market.build_dataset --check

paired-reproduce: dataset-verify benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.paired.reproduce --check

paired-live-development: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.paired.live --split development

paired-live-held-out: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.paired.live --split held_out

paired-analysis-verify: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.paired.analyze \
		--input benchmarks/paired/results/gemini-held_out.json \
		--output benchmarks/paired/analysis/held_out.json \
		--report benchmarks/paired/analysis/HELD_OUT_REPORT.md \
		--title "Paired held-out statistical report" --check

paired-promotion-verify: benchmark-bootstrap
	$(BENCHMARK_UV) run --project benchmarks/market --frozen --python 3.11.9 \
		python -m benchmarks.paired.gate \
		--result benchmarks/paired/results/gemini-held_out.json \
		--analysis benchmarks/paired/analysis/held_out.json \
		--policy benchmarks/paired/promotion-policy.json \
		--pricing benchmarks/paired/pricing.json \
		--output benchmarks/paired/promotion/decision.json \
		--report benchmarks/paired/promotion/CANARY_DECISION.md --check

external-reproduce: benchmark-bootstrap
	@test -z "$$(git status --porcelain --untracked-files=no)" || \
		(echo "tracked checkout must be clean before external reproduction"; exit 1)
	$(BENCHMARK_UV) sync --frozen --extra dev --python 3.11.9
	.venv/bin/python scripts/release_contract.py
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
	.venv/bin/mypy
	.venv/bin/bandit --configfile pyproject.toml --recursive src
	.venv/bin/pytest
	.venv/bin/coverage report \
		--include="src/agent_context_engine/codec/events.py,src/agent_context_engine/domain/events.py,src/agent_context_engine/store/sqlite_ledger.py" \
		--fail-under=100
	.venv/bin/python -m build --no-isolation
	@set -eu; wheel_env=$$(mktemp -d /tmp/agent-context-engine-wheel.XXXXXX); \
		trap 'rm -rf "$$wheel_env"' EXIT; \
		$(BENCHMARK_UV) venv --python 3.11.9 "$$wheel_env" >/dev/null; \
		$(BENCHMARK_UV) pip install --python "$$wheel_env/bin/python" dist/*.whl >/dev/null; \
		(cd /tmp && "$$wheel_env/bin/python" -c \
			'import agent_context_engine; assert agent_context_engine.__version__ == "0.4.0a1"')
	@set -eu; locked_requirements=$$(mktemp /tmp/agent-context-engine-lock.XXXXXX); \
		trap 'rm -f "$$locked_requirements"' EXIT; \
		$(BENCHMARK_UV) export --quiet --frozen --extra dev --no-emit-project \
			--output-file "$$locked_requirements" >/dev/null; \
		.venv/bin/pip-audit --strict --require-hashes --requirement "$$locked_requirements"
	$(MAKE) dataset-verify
	$(MAKE) accountability-contract-verify
	$(MAKE) hardening-dataset-verify
	$(MAKE) hardening-policy-verify
	$(MAKE) context-economics-verify
	$(MAKE) successor-reproduce
	$(MAKE) successor-development-verify
	$(MAKE) successor-sealed-verify
	$(MAKE) evidence-reconciliation-verify
	$(MAKE) operational-drill-verify
	$(MAKE) final-evidence-verify
	$(MAKE) reproduction-contract-verify
	$(MAKE) canary-readiness-verify
	$(MAKE) paired-reproduce
	$(MAKE) paired-analysis-verify
	$(MAKE) paired-promotion-verify
	$(MAKE) benchmark-reproduce
	@test -z "$$(git status --porcelain --untracked-files=no)" || \
		(echo "reproduction changed tracked files"; exit 1)
	@echo "external reproduction complete: $$(git rev-parse HEAD)"
