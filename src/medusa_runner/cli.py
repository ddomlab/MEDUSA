"""
CLI entry point for the MEDUSA YAML experiment interpreter.
Usage:
    medusa-run experiment.yaml
    medusa-run experiment.yaml --dry-run --output compiled.yaml
    medusa-run experiment.yaml --sim
    medusa-run --init
    python3 -m medusa_runner experiment.yaml
"""

import argparse
import sys
from pathlib import Path

from .paths import Workdir
from .runner import ExperimentRunner
from .utils import parse_step_ranges


def main():
    parser = argparse.ArgumentParser(
        description="MEDUSA YAML experiment interpreter.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  medusa-run experiment.yaml
  medusa-run experiment.yaml --dry-run
  medusa-run experiment.yaml --dry-run --output compiled.yaml
  medusa-run experiment.yaml --sim
  medusa-run experiment.yaml --sim --output compiled.yaml
        """,
    )
    parser.add_argument("yaml_file", type=Path, nargs="?", help="Path to experiment YAML file.")
    parser.add_argument(
        "--init",
        action="store_true",
        help="Set up the working directory (folders and missing default settings) and exit.",
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Simulate execution without issuing any hardware commands.",
    )
    mode_group.add_argument(
        "--sim",
        action="store_true",
        default=False,
        help=(
            "Run against the Medusa simulation environment. Hardware drivers are "
            "replaced with simulators; timing is not enforced. Requires medusa.sim."
        ),
    )

    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        default=False,
        help="Skip the confirmation prompt and start immediately (live mode only).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        metavar="FILE",
        help=(
            "Write compiled logical-action summary to FILE (YAML format). "
            "When --sim is active, also writes a <FILE>_sim_snapshot.json alongside it."
        ),
    )
    parser.add_argument(
        "--eln-exp-id",
        "--eln",
        type=int,
        default=None,
        help=(
            "Experiment ID to upload yaml and metadata to ELN. Requires ELN_API_KEY environment variable to be set."
        ),
    )
    parser.add_argument(
        "--steps",
        nargs="+",
        metavar="RANGE",
        default=None,
        help=(
            "Only execute steps in the specified ranges (1-indexed). "
            "Accepts individual steps and inclusive ranges joined by ':' or '-'. "
            "Example: --steps 1:5 30:36  or  --steps 3 7 30-36"
        ),
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        metavar="N",
        help="Random seed for reproducible transfer ordering when transfer_order is 'random'.",
    )
    parser.add_argument(
        "--workdir",
        type=Path,
        default=None,
        metavar="DIR",
        help=(
            "Working directory holding logs/, config/, graphs/, and programs/. "
            "Defaults to $MEDUSA_WORKDIR, then the current directory."
        ),
    )
    parser.add_argument(
        "--graph-override",
        type=str,
        default=None,
        metavar="GRAPH_LAYOUT",
        help=(
            "Override the graph layout metadata field in the compiled output. "
            "This is useful for specifying a custom graph layout when the experiment "
            "YAML does not include one."
        ),
    )
    args = parser.parse_args()

    workdir = Workdir(args.workdir)

    if args.init:
        for path in workdir.add_missing_defaults():
            print(f"Added {path}")
        print(f"Working directory ready: {workdir.root}")
        return
    if args.yaml_file is None:
        parser.error("yaml_file is required")

    yaml_file = args.yaml_file
    if not yaml_file.exists():
        # Bare filenames also resolve against the workdir's programs/ directory
        in_programs = workdir.programs / yaml_file
        if in_programs.exists():
            yaml_file = in_programs
        else:
            print(f"Error: file not found: {args.yaml_file}")
            sys.exit(1)

    if args.steps:
        # Syntax check only — open-ended ranges like "3:" resolve after compilation
        try:
            parse_step_ranges(args.steps, total=999999)
        except ValueError as e:
            print(f"Error parsing --steps: {e}")
            sys.exit(1)

    if not args.dry_run:
        for path in workdir.add_missing_defaults():
            print(f"Added missing default settings: {path}")

    runner = ExperimentRunner(
        yaml_path=yaml_file,
        dry_run=args.dry_run,
        sim=args.sim,
        output_path=args.output,
        yes=args.yes,
        eln_exp_id=args.eln_exp_id,
        step_ranges=args.steps,
        random_seed=args.seed,
        workdir=workdir,
        graph_override=args.graph_override,
    )
    runner.run()


if __name__ == "__main__":
    main()
