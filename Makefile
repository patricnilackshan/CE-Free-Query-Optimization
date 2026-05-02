# DB Internals Project — Reproducibility entry-points
#
# Usage:
#   make help                show available targets
#   make analysis            recompute C2 features, C3 simulation, significance
#   make multitrial-job      run multi-trial JOB benchmarks (~2.5h)
#   make multitrial-tpcds    run multi-trial TPC-DS benchmarks (~5h)
#   make significance        recompute paired Wilcoxon + bootstrap CIs
#   make figures             regenerate paper figures
#   make zip                 build distributable zip excluding internal files

PYTHON ?= /home/ubuntu/minicondadai_py311/bin/conda run -n db-internals python
DBPROJ_ROOT ?= $(shell pwd)
export DBPROJ_ROOT

.PHONY: help
help:
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*##' '{printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

.PHONY: analysis
analysis:  ## Recompute C2 features, C3 simulation, significance tests
	$(PYTHON) experiments/analyze_c2.py
	$(PYTHON) experiments/graph_features_c6.py
	$(PYTHON) experiments/adaptive_c3.py
	$(PYTHON) experiments/significance.py

.PHONY: significance
significance:  ## Recompute paired Wilcoxon + bootstrap CIs + penalty sweep
	$(PYTHON) experiments/significance.py

.PHONY: multitrial-job
multitrial-job:  ## Run multi-trial JOB benchmarks (NI + IX, ~2.5h)
	$(PYTHON) experiments/run_benchmark_multitrial.py --db imdb --scenario nonindexed --trials 5
	$(PYTHON) experiments/run_benchmark_multitrial.py --db imdb --scenario indexed    --trials 5

.PHONY: multitrial-tpcds
multitrial-tpcds:  ## Run multi-trial TPC-DS benchmarks (NI + IX, ~5h)
	$(PYTHON) experiments/run_benchmark_multitrial.py --db tpcds --scenario nonindexed --trials 5
	$(PYTHON) experiments/run_benchmark_multitrial.py --db tpcds --scenario indexed    --trials 5

.PHONY: figures
figures:  ## Regenerate paper figures
	$(PYTHON) paper/gen_figures.py

.PHONY: zip
zip:  ## Build distributable zip (excludes internal files)
	cd $(DBPROJ_ROOT) && zip -r /tmp/DB_Project_code.zip . \
	    --exclude '*.git/*' '*/.git/*' '.claude/*' \
	    'CLAUDE.md' 'PROJECT_RESEARCH.md' \
	    'imdb/*.csv' 'imdb/imdb.tgz' 'tpcds-data/*' \
	    '__pycache__/*' '*/__pycache__/*' '*.pyc' '*.pyo' \
	    'results/logs/*' 'docs/proposal_moodle.txt' \
	    'paper/*.aux' 'paper/*.out' 'paper/*.bbl' 'paper/*.blg' \
	    'paper/*.fls' 'paper/*.fdb_latexmk' 'paper/*.synctex.gz' \
	    && mv /tmp/DB_Project_code.zip $(HOME)/DB_Project_code.zip \
	    && echo "Wrote: $(HOME)/DB_Project_code.zip"

.PHONY: test
test:  ## Run smoke tests on analysis artefacts (no DB needed)
	$(PYTHON) experiments/smoke_test.py

.PHONY: clean
clean:  ## Remove generated artefacts (keeps results/ and paper/figures/)
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -name '*.pyc' -delete
	rm -f paper/*.aux paper/*.out paper/*.bbl paper/*.blg paper/*.log
