.PHONY: install test sim experiment judge-validate run
install:
	uv venv --python 3.12
	uv pip install fastapi "uvicorn[standard]" httpx "pydantic>=2" pytest matplotlib
test:            ## 11 offline unit tests (no key)
	.venv/bin/python -m pytest -q
sim:             ## offline demo: scripted regression -> auto-rollback (no key)
	.venv/bin/python -m app.sim
experiment:      ## THE measured runs: 5 real regressions + 3 A/A nulls (needs ANTHROPIC_API_KEY)
	.venv/bin/python -m app.experiment
	.venv/bin/python scripts/plot_runs.py
judge-validate:  ## measure the judge against human labels (needs ANTHROPIC_API_KEY)
	.venv/bin/python -c "import json; from app.judge import validate_judge; \
	v = validate_judge(json.load(open('eval/judge_labels.json'))); \
	print(f\"judge {v['model']} prompt={v['prompt_version']}: n={v['n']} MAE={v['mae']} agreement@0.6={v['agreement']}\")"
run:             ## feature-flag proxy API on :8000 (real LLM mode if key present)
	.venv/bin/python -m uvicorn app.api:app --reload --port 8000
