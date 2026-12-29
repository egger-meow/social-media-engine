PYTHON ?= python3
CAMPAIGN ?= examples/campaign.json

.PHONY: check rehearsal
check:
	$(PYTHON) -m pytest -o addopts= -q

rehearsal:
	$(PYTHON) scripts/rehearsal.py "$(CAMPAIGN)"
