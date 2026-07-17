# MEDUSA package refactor — cross-repo compatibility notes

The MEDUSA runner repo was restructured (branch `big-refactor`, 2026-07-10)
from a standalone `experimentrunner.py` script into an installable
`medusa-runner` package with a new working-directory layout:

| Old | New |
|---|---|
| `experimentrunner.py` (monolith) | `src/medusa_runner/` package; `medusa-run` console script; root `experimentrunner.py` kept as a compatibility shim |
| `tasks_yaml/` | `programs/` |
| `tasks/config/*.json` (graphs) | `graphs/` |
| `tasks/config/apikey.yaml`, `tasks/config/default_settings/` | `config/` |
| `tasks/*.py` | `tests/` |
| `logs/` | `logs/` (unchanged) |

The runner resolves these directories against a working directory:
`--workdir` flag → `$MEDUSA_WORKDIR` → current directory. The shim pins the
workdir to the repo root, so existing `python3 experimentrunner.py ...`
invocations behave exactly as before.

**Unchanged contracts** (no action needed): all `/tmp` files
(`medusa_compiled.yaml`, `current_graph.json`, `medusa_intervention.json`/`.ack`),
the CLI flags (`--sim`, `--dry-run`, `--yes`, `--output`, `--eln`, `--steps`,
`--seed`), the experiment YAML schema, and the graph JSON schema.

## medusa-server

`config.yml` (and `config-ex.yml`) path updates on the lab machine:

```yaml
managed_directories:
  logs: /home/medusa/MEDUSA/logs            # unchanged
  programs: /home/medusa/MEDUSA/programs    # was .../tasks_yaml
  graphs: /home/medusa/MEDUSA/graphs        # new: exposes graphs to the file API / graph editor

control:
  tasks_yaml_dir: ~/MEDUSA/programs         # was ~/MEDUSA/tasks_yaml
  experiment_runner: ~/MEDUSA/experimentrunner.py   # unchanged (shim)

eln_api_key_path: "/home/medusa/MEDUSA/config/apikey.yaml"  # was .../tasks/config/apikey.yaml
```

No code changes required while the shim exists. Optional later cleanup:
have `control_blueprint.py` launch `medusa-run <yaml> ...` (or
`python3 -m medusa_runner`) with `MEDUSA_WORKDIR=/home/medusa/MEDUSA` in the
environment, then delete the shim and rename the `tasks_yaml_dir` config key
to `programs_dir`.

## medusa-graph-editor

- **medusa_yaml_editor**: `metadata.graph_layout` is now resolved against
  `MEDUSA/graphs/`, so values should be bare filenames
  (`10Valve_6BlueValve.json`), not `config/10Valve_6BlueValve.json`. Update
  `schema.yaml` docs/defaults and `example_yaml.yaml`. Legacy `config/...`
  values keep working — the runner falls back to the basename.
- **medusa_graph_editor**: save/load graphs via the new `graphs` managed
  directory once medusa-server exposes it (was previously done ad hoc under
  the runner's `tasks/config/`). No schema change.
- **medusa-tui**: no changes — it consumes `/control` and already calls its
  program listing "programs".

## Live command loop (await_command) — added 2026-07-17

The runner supports two new action types:

- `await_command` — enters a polling loop on a command file
  (`/tmp/medusa_live_commands.yaml` by default; override with `command_file`;
  poll every `poll_interval` seconds, default 2.0). The file is deleted on
  entry, then read as a **YAML list of raw actions**; entries appended to the
  list are compiled and executed as they arrive. Appending
  `- action: exit_await_command` ends the loop. Skipped in `--dry-run`.
- `exit_await_command` — outside a loop (i.e. as a plan action) it is a
  silent no-op.

After a session ends, the received actions are spliced into the compiled
plan (and `/tmp/medusa_compiled.yaml` is rewritten), bookended by
`await_command`/`exit_await_command` markers carrying `dummy: true` and
timestamps. Compiled output is now directly re-runnable: the runner accepts
compiled-format files (top-level `stages:`, no `treatments:`), the compiled
metadata includes `graph_layout`, and a `dummy: true` `await_command` never
re-enters the loop — so an ELN-uploaded compiled plan replays a live session
verbatim.

Cross-repo follow-ups:

- **medusa_yaml_editor**: add `await_command` (optional `poll_interval`,
  `command_file`) and `exit_await_command` to `schema.yaml`.
- **medusa-server**: optionally add a `/control` endpoint that appends
  actions to `/tmp/medusa_live_commands.yaml` so the web UI / medusa-tui can
  drive a live session; the file path is the contract.

## themachine-pycontrol / device drivers

No changes. `Medusa(defaults_dir=...)` still receives a dotted module path
(now `config.default_settings`); the runner puts the workdir on `sys.path`
so `importlib.resources` resolves it. A future pycontrol improvement would be
accepting a filesystem path for `defaults_dir`, removing that sys.path trick.

## Lab machine deployment (/home/medusa/MEDUSA)

```bash
git pull && git checkout big-refactor
mv tasks_yaml programs
mkdir -p graphs config
mv tasks/config/*.json graphs/
mv tasks/config/apikey.yaml tasks/config/default_settings config/
mv tasks/config/slackbot.py config/ 2>/dev/null; rm -rf tasks tasks_yaml
pip install -e .        # inside the MEDUSA conda env
```

Then apply the medusa-server `config.yml` edits above and restart the server.
Existing program YAMLs keep working (graph_layout fallback); updating them to
bare graph filenames is recommended.
