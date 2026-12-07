.PHONY: show control
PYTHON := .venv/bin/python

show control:
	@test -n "$(WORKSPACE)" || { echo "usage: make $@ WORKSPACE=home.sloon"; exit 2; }
	$(PYTHON) -m sloon --workspace "$(WORKSPACE)" app
