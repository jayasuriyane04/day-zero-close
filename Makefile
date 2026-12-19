DATA ?= data/lenskart
PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,$(if $(wildcard .venv/Scripts/python.exe),.venv/Scripts/python.exe,uv run --frozen python))
.PHONY: close eval ui test
close:
	$(PY) -m close0 "$(DATA)"
eval:
	$(PY) -m close0.evals "$(DATA)"
ui:
	$(PY) -m close0.launch
test:
	$(PY) -m pytest -q
