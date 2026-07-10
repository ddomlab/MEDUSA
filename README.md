# MEDUSA

YAML-based experiment runner for the MEDUSA laboratory automation platform.
The interpreter lives in the installable `medusa-runner` package under
[src/medusa_runner/](src/medusa_runner/); experiments are described as YAML
"programs" and executed against the `medusa` hardware-control package
(themachine-pycontrol).

This repository also references GitLab submodules (some private); see
https://gitlab.com/aspuru-guzik-group/self-driving-lab. Device modules can be
pulled with `git submodule update --remote --merge`.

## Installation

```bash
conda env create -f environment.yml
conda activate MEDUSA
pip install -e .
pre-commit install
```

## Usage

```bash
medusa-run programs/experiment.yaml            # live run (asks for confirmation)
medusa-run experiment.yaml --dry-run           # log only, no hardware; bare names resolve in programs/
medusa-run experiment.yaml --sim               # run against medusa.sim (see sim.md)
medusa-run experiment.yaml --sim --output compiled.yaml
medusa-run experiment.yaml --steps 1:5 30:36   # execute a subset of steps
python3 -m medusa_runner experiment.yaml       # equivalent module form
```

`experimentrunner.py` at the repo root is a backwards-compatible shim for
callers (e.g. medusa-server's control blueprint) that still invoke
`python3 experimentrunner.py ...`; it pins the working directory to this repo.

## Working directory layout

The runner resolves everything against a working directory (`--workdir`,
`$MEDUSA_WORKDIR`, or the current directory):

| Directory | Contents |
|---|---|
| `programs/` | Experiment YAML files (served as the "programs" managed dir by medusa-server) |
| `graphs/` | Machine graph JSONs (`nodes`/`links`), referenced by `metadata.graph_layout` |
| `config/` | `default_settings/` (device defaults), `apikey.yaml` (ELN key — never commit), optional `slackbot.py` |
| `logs/` | Run logs |
| `tests/` | Unit tests (`python3 -m unittest discover -s tests`) and legacy scripts |

## Package layout

| Module | Responsibility |
|---|---|
| `medusa_runner.cli` | Argument parsing / entry point (`medusa-run`) |
| `medusa_runner.runner` | `ExperimentRunner` — orchestration, stage scheduling, step filtering |
| `medusa_runner.compiler` | `ExperimentCompiler` — YAML → flat compiled action plan (no hardware) |
| `medusa_runner.executor` | `ActionExecutor` — dispatches compiled actions to Medusa (live/sim/dry-run) |
| `medusa_runner.models` | `Treatment`, `ExperimentStage`, transfer defaults |
| `medusa_runner.validation` | YAML loading and structural validation |
| `medusa_runner.eln` | `ELNReporter` — elabFTW uploads and pth reporting |
| `medusa_runner.paths` | Working-directory layout and shared `/tmp` contract paths |
| `medusa_runner.utils` | Duration/step-range parsing, logging, Slack alerts |
