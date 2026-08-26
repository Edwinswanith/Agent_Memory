PYTHON ?= python3
BENCHMARK_BOOTSTRAP := .benchmark-tools
BENCHMARK_UV := $(BENCHMARK_BOOTSTRAP)/bin/uv

.PHONY: benchmark-bootstrap benchmark-live benchmark-reproduce dataset-verify paired-analysis-verify paired-live-development paired-live-held-out paired-promotion-verify paired-reproduce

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
