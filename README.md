# MEDUSA

YAML-based experiment runner for the MEDUSA laboratory automation platform.
The interpreter lives in the installable `medusa-runner` package under
[src/medusa_runner/](src/medusa_runner/); experiments are described as YAML
"programs" and executed against the `medusa` hardware-control package
(themachine-pycontrol).

## Installation

The device drivers (`matterlab-*`) and the hardware-control package
(`medusa-sdl`) are published on PyPI, but development uses editable checkouts of
their source repos so driver changes are picked up without a reinstall.
`[tool.uv.sources]` in [pyproject.toml](pyproject.toml) redirects each
dependency to `../matterlab/<dir>`. That table is uv-only metadata and is not
written into the built wheel, so a production install resolves the same
dependencies from PyPI.

### Development

The sibling checkouts are a hard prerequisite — `uv sync` fails with
`Distribution not found at: .../matterlab/balances` if they are missing. They
are separate repositories, not submodules.

Clone this repo and the drivers as siblings:

```
<parent>/
├── MEDUSA/          # this repository
└── matterlab/
    ├── balances/  hotplates/  pressuregauge/  pumps/
    ├── relays/    serial-device/  valves/
    └── themachine-pycontrol/
```

```bash
mkdir -p matterlab && cd matterlab
BASE=git@gitlab.com:aspuru-guzik-group/self-driving-lab
for repo in balances hotplates pressuregauge pumps relays serial-device valves; do
    git clone $BASE/devices/$repo.git
done
git clone $BASE/instruments/themachine-pycontrol.git
cd ../MEDUSA
```

The directory names must match the paths in `[tool.uv.sources]` exactly —
note `pressuregauge` (no hyphen) and `themachine-pycontrol`, which provides the
`medusa-sdl` package.

Then:

```bash
uv sync                    # creates .venv with all eight checkouts editable
uvx pre-commit install     # optional: ruff lint/format on commit
```

`uv sync` is the only build step. Run commands with `uv run medusa-run ...`, or
activate the environment (`source .venv/bin/activate`) to use the bare
`medusa-run` form shown below.

Optional bits of local setup:

- `programs/`, `graphs/`, and `logs/` are gitignored, so a fresh clone has none
  of them. `medusa-run` and the medusa-server editors create files there;
  create the directories if you are populating them by hand.
- `medusa-run --init` creates the working directory's folders and default
  settings. A live or simulated run also adds any that are missing.
- `config/apikey.yaml` (`ELN_API_KEY: <key>`) enables elabFTW uploads. It is
  gitignored and never committed. The `ELN_API_KEY` environment variable works
  as a fallback; without either, ELN reporting is skipped.

### Production

`medusa-runner` is this repository ([src/medusa_runner/](src/medusa_runner/)) —
it is not fetched from anywhere. A production install means installing this
package while letting its dependencies come from PyPI, so the deployment machine
needs no `matterlab/` checkouts.

Build a wheel from this repo and install that on the target machine:

```bash
uv build --wheel                                  # -> dist/medusa_runner-*.whl
pip install dist/medusa_runner-1.0.0-py3-none-any.whl
```

The wheel's metadata contains plain requirements (`Requires-Dist:
matterlab-pumps`, etc.), so this pulls the drivers and `medusa-sdl` from PyPI.

To install directly from a checkout instead, **pass `--no-sources`**:

```bash
uv pip install --no-sources .
```

Without that flag `uv pip install .` honours `[tool.uv.sources]` and installs
the drivers from `../matterlab/*`, which is the development layout, not a
production one. `uv build` and plain `pip install` are unaffected — they never
read that table.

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
`$MEDUSA_WORKDIR`, or the current directory). It can be anywhere, and on a lab
machine it is best kept outside this checkout, for example `~/medusa-data`:

| Directory | Contents |
|---|---|
| `programs/` | Experiment YAML files (served as the "programs" managed dir by medusa-server) |
| `graphs/` | Machine graph JSONs (`nodes`/`links`), referenced by `metadata.graph_layout` |
| `config/` | `default_settings/` (device defaults), `live_control.yaml` (live session program), `apikey.yaml` (ELN key — never commit), optional `server.yml` (shared with medusa-server) and `slackbot.py` |
| `logs/` | Run logs |

The originals of `default_settings/` and `live_control.yaml` are in
[src/medusa_runner/defaults/](src/medusa_runner/defaults/). Files already in the
working directory are never overwritten.

The runner reads `eln_url`, `pth_url` and `pth_dashboard_url` from
`config/server.yml` if it is there, and otherwise uses the lab's addresses.

Files shared with medusa-server while a run is active stay in `/tmp` (see
`medusa_runner.paths`). There is one set per machine, so only one run can be in
progress at a time, including `--sim` and `--dry-run`. A second one stops with
"Not started" (`medusa_runner.run_lock`).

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
| `medusa_runner.versions` | Git commits of the installed code, recorded with each ELN upload |
| `medusa_runner.run_lock` | One run at a time on this device |
| `medusa_runner.paths` | Working-directory layout and shared `/tmp` contract paths |
| `medusa_runner.utils` | Duration/step-range parsing, logging, Slack alerts |
