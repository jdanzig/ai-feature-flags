.PHONY: install test sim run
install:
	uv venv --python 3.12
	uv pip install fastapi "uvicorn[standard]" httpx "pydantic>=2" pytest
test:
	.venv/bin/python -m pytest -q
sim:        ## drive traffic, inject a regression, watch auto-rollback
	.venv/bin/python -m app.sim
run:        ## feature-flag proxy API on :8000
	.venv/bin/python -m uvicorn app.api:app --reload --port 8000
