"""Entry point for the pure native StoryLoom desktop application."""

from __future__ import annotations

import argparse
import os

from storyloom import __version__
from storyloom.desktop.config import desktop_config
from storyloom.desktop.paths import working_directory
from storyloom.desktop.state import demo_enabled


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="StoryLoom native desktop application")
    parser.add_argument(
        "--demo", action="store_true", help="Use an isolated offline demo workspace."
    )
    parser.add_argument("--config", help="Use an explicit StoryLoom TOML configuration file.")
    parser.add_argument("--version", action="version", version=f"StoryLoom {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    os.chdir(working_directory())
    config = desktop_config(
        demo=args.demo or (args.config is None and demo_enabled()), config_path=args.config
    )
    from storyloom.native.app import run_native

    run_native(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
