# Retiring Amplitude

A design and a working local prototype for replacing Amplitude with product analytics built on the data warehouse, where people and AI agents read the same metric definitions.

## Where to start

1. [DESIGN_SHORT.md](DESIGN_SHORT.md): the overview.
2. [DESIGN.md](DESIGN.md): the full design, with trade-offs, assumptions and open questions.
3. [prototype/README.md](prototype/README.md): what the prototype does, the expected answers, and how the numbers are checked.

The original brief is in [Assignment.md](Assignment.md).

## Run the prototype

You need Python 3.11, 3.12 or 3.13, and internet access for pip. No cloud account or API key. From this folder (`python3` on macOS and Linux):

```powershell
python prototype/run.py
```

The first run takes 3 to 5 minutes and ends with `READY`. One `dbt build` warning is intended. Then open `prototype/charts/metrics.html`, or ask questions through Claude Code as described in the [prototype README](prototype/README.md#with-claude-code).
