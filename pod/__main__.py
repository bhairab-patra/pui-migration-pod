"""`python -m pod` starts the application. `python -m pod index <library>` indexes from a terminal."""
import argparse

from . import indexer, server


def main():
    parser = argparse.ArgumentParser(prog="pod")
    commands = parser.add_subparsers(dest="command")
    p = commands.add_parser("ui", help="start the web application (default)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p = commands.add_parser("index", help="index the UI library")
    p.add_argument("source", help="git URL or folder")
    p.add_argument("--ref")
    p.add_argument("--force", action="store_true")
    p = commands.add_parser("validate", help="compare an app folder with its last commit: is everything still possible?")
    p.add_argument("app", help="the migrated app folder (a git repository)")
    p.add_argument("--json", action="store_true", help="print the full report as JSON")
    p = commands.add_parser("model-check", help="try an AI model on small sample components before you migrate with it (uses tokens)")
    p.add_argument("--model", help="the model to try; without it, the one in .env")
    p.add_argument("--yes", action="store_true", help="do not ask before the calls are made")
    args = parser.parse_args()

    if args.command == "index":
        path, built = indexer.index(args.source, args.ref, args.force)
        print(f"{'Indexed' if built else 'Cached, skipped'}: {path}")
    elif args.command == "validate":
        import sys
        from . import validate_cli
        sys.exit(validate_cli.main(args.app, args.json))
    elif args.command == "model-check":
        import sys
        from . import model_check
        sys.exit(model_check.main(args.model, args.yes))
    else:
        server.serve(getattr(args, "port", 8765), not getattr(args, "no_browser", False))


if __name__ == "__main__":
    main()
