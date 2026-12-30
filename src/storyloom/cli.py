"""Command-line entry point for StoryLoom."""

import argparse

from storyloom import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="storyloom",
        description="Local-first writing, AI assistance, and image-prompt workbench.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("start", help="Start the local web application (default).")
    subparsers.add_parser("doctor", help="Check the local environment and configured providers.")
    subparsers.add_parser(
        "demo", help="Start with built-in fictional data and local fake providers."
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command in (None, "start"):
        from storyloom.app import run

        run(demo=False)
    elif args.command == "doctor":
        from storyloom.doctor import run_doctor

        run_doctor()
    elif args.command == "demo":
        from storyloom.app import run

        run(demo=True)


if __name__ == "__main__":
    main()
