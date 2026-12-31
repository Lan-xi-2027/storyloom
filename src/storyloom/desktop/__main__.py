"""Native StoryLoom desktop entry point."""

from __future__ import annotations

import argparse
import os
from contextlib import suppress

from storyloom import __version__
from storyloom.desktop.paths import working_directory
from storyloom.desktop.runtime import DesktopServer, desktop_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="StoryLoom native desktop application")
    parser.add_argument(
        "--demo", action="store_true", help="Use an isolated offline demo workspace."
    )
    parser.add_argument("--config", help="Use an explicit StoryLoom TOML configuration file.")
    parser.add_argument(
        "--no-window",
        action="store_true",
        help="Run only the local service for packaging smoke tests.",
    )
    parser.add_argument("--ready-file", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"StoryLoom {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    os.chdir(working_directory())
    from storyloom.desktop.state import demo_enabled

    demo = args.demo or (args.config is None and demo_enabled())
    server = DesktopServer(desktop_config(demo=demo, config_path=args.config))
    try:
        url = server.start()
        if args.ready_file:
            from pathlib import Path

            Path(args.ready_file).write_text(url, encoding="ascii")
        if args.no_window:
            with suppress(KeyboardInterrupt):
                server.thread.join()
            return 0
        import webview

        from storyloom.desktop.window import DesktopWindow

        shell = DesktopWindow(
            server,
            lambda: desktop_config(
                demo=args.demo or (args.config is None and demo_enabled()),
                config_path=args.config,
            ),
        )
        server.on_restart = shell.reload
        shell.run(
            webview.create_window,
            lambda **kwargs: webview.start(
                storage_path=str(working_directory() / "webview"), **kwargs
            ),
        )
        return 0
    except ImportError:
        print("Desktop mode requires pywebview. Install storyloom[desktop] or use storyloom.")
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        server.stop()


if __name__ == "__main__":
    raise SystemExit(main())
