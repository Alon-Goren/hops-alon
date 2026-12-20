"""Set up and run the whole prototype with one command, on Windows, macOS or Linux.

Creates .venv, installs requirements.txt, generates the data, builds and tests every dbt model, asks the three
questions the way an agent would, and draws the charts. Safe to re-run. Uses only the standard library.

Usage:  python prototype/run.py          (python3 on macOS / Linux)
"""
import json
import os
import pathlib
import subprocess
import sys
import time
import venv

ROOT = pathlib.Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
BIN = pathlib.Path(".venv") / ("Scripts" if WINDOWS else "bin")
PY, DBT = str(ROOT / BIN / "python"), str(ROOT / BIN / "dbt")


def step(title: str, cmd: list, cwd: pathlib.Path = ROOT) -> None:
    print(f"\n=== {title}", flush=True)
    start = time.time()
    if subprocess.run(cmd, cwd=cwd).returncode:
        sys.exit(f"FAILED: {title}")
    print(f"    done in {time.time() - start:.0f}s", flush=True)


def main() -> None:
    if not (3, 11) <= sys.version_info[:2] <= (3, 13):
        sys.exit(f"Use Python 3.11, 3.12 or 3.13 (this is {sys.version.split()[0]}).")
    if not (ROOT / BIN / ("python.exe" if WINDOWS else "python")).exists():
        print("=== Create .venv", flush=True)
        venv.create(ROOT / ".venv", with_pip=True)
    step("Install dependencies (2-3 minutes the first time)",
         [PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", "requirements.txt"])
    step("Generate raw data", [PY, "prototype/data/generate.py"])
    step("dbt build: models and tests (expect one intended WARN: unmapped_stripe_customers)",
         [DBT, "build", "--profiles-dir", ".", "--full-refresh"], ROOT / "prototype" / "dbt")
    step("Ask the three questions through the agent's tools", [PY, "prototype/mcp/metrics_server.py", "--demo"])
    step("Draw the charts", [PY, "prototype/charts/build_charts.py"])

    # .mcp.json is committed with the Windows path; point it at this machine's interpreter when that differs.
    config = ROOT / ".mcp.json"
    mcp = json.loads(config.read_text(encoding="utf-8"))
    command = (BIN / "python").as_posix()
    if mcp["mcpServers"]["hops-metrics"]["command"] != command:
        mcp["mcpServers"]["hops-metrics"]["command"] = command
        config.write_text(json.dumps(mcp, indent=2) + "\n", encoding="utf-8")
        print(f"\nUpdated .mcp.json for this machine ({command}).")
    print("\nREADY. Open prototype/charts/metrics.html, or restart Claude Code in the repo root, approve the\n"
          "`hops-metrics` server and ask: How did skills adoption change after the second rollout wave?")


if __name__ == "__main__":
    main()
