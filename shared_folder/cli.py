"""Command-line entry point for humans and file-capable agents."""
import argparse
import json
import os
from pathlib import Path
import sys

from . import __version__, migration, projects, gbrain, snapshot, navigation
from .workspace import init_workspace, operation, validate

def parser():
    ap = argparse.ArgumentParser(prog="shared-folder", description="A human-readable workspace for existing agent teams.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--root", type=Path, required=True, help="Owner-selected memory folder outside this checkout")
    commands = ap.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Initialize an empty private workspace").set_defaults(func=lambda args: init_workspace(args.root))
    migration.add_commands(commands)
    projects.add_commands(commands)
    gbrain.add_commands(commands)
    snapshot.add_commands(commands)
    navigation.add_commands(commands)
    return ap

def refresh_catalogue(root):
    try:
        navigation.catalogue(root)
    except (ValueError, KeyError, OSError) as exc:
        print(f"Files saved. Regenerate the owner index with catalogue after resolving: {exc}", file=sys.stderr)

def main(argv=None):
    args = parser().parse_args(argv)
    given = args.root.expanduser().absolute()
    if given.is_symlink():
        print("Use the physical workspace path instead of a final symlink.", file=sys.stderr)
        return 2
    args.root = given.resolve()
    checkout = Path(__file__).resolve().parent.parent
    if (not (checkout / "pyproject.toml").is_file() and not (checkout / ".git").exists()):
        checkout = None
    if checkout and (args.root.is_relative_to(checkout) or checkout.is_relative_to(args.root)):
        print("Choose a workspace independent of the distribution checkout.", file=sys.stderr)
        return 2
    old_mask = os.umask(0o077)
    try:
        if args.command in {"init", "scan", "restore"}:
            result = args.func(args)
            if args.command in {"init", "restore"}:
                with operation(args.root):
                    refresh_catalogue(args.root)
        else:
            validate(args.root)
            with operation(args.root, exclusive=args.command == "backup"):
                result = args.func(args)
                if args.command in {"migrate", "rollback", "create-project", "intake", "artifact", "project-map"}:
                    refresh_catalogue(args.root)
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"shared-folder: {exc}", file=sys.stderr)
        return 1
    finally:
        os.umask(old_mask)
