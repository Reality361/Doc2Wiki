"""Command line workflow for reviewing and approving a local import."""

import argparse
from difflib import unified_diff
import json
from pathlib import Path
import sqlite3
import sys

from . import __version__
from .store import open_wiki


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description="Review document imports for a Markdown wiki.")
    cli.add_argument("--version", action="version", version=f"Doc2Wiki {__version__}")
    cli.add_argument("--wiki", type=Path, default=Path("wiki"), help="Output directory (default: wiki)")
    cli.add_argument("--state-dir", type=Path, help="Private SQLite state directory, outside the wiki")
    commands = cli.add_subparsers(dest="command", required=True)
    intake = commands.add_parser("import", help="Create a dry-run plan from local files or directories")
    intake.add_argument("paths", nargs="+", type=Path)
    intake.add_argument("--source", default="", help="Private provenance label for these files")
    view = commands.add_parser("show", help="Display an import plan and its text diffs")
    view.add_argument("plan", type=int)
    apply = commands.add_parser("apply", help="Approve and apply a reviewed plan")
    apply.add_argument("plan", type=int)
    commands.add_parser("undo", help="Undo the latest applied import")
    commands.add_parser("sources", help="Print private source paths, labels and hashes")
    return cli


def summarize(plan: dict) -> None:
    for event in plan["events"]:
        print(f"{event['action']:9} {event['path']}")
        for warning in event.get("warnings", []):
            print(f"          Review: {warning}")
    print(f"Wiki file changes: {len(plan['changes'])}")


def show(plan: dict) -> None:
    summarize(plan)
    for name, after in plan["changes"].items():
        before = plan["before_files"][name]
        if name.endswith((".md", ".json")):
            old = before.decode("utf-8").splitlines() if before is not None else []
            new = after.decode("utf-8").splitlines() if after is not None else []
            for line in unified_diff(old, new, fromfile=f"before/{name}", tofile=f"after/{name}", lineterm=""):
                print(line)
        else:
            action = "remove" if after is None else "replace" if before is not None else "add"
            size = len(after) if after is not None else len(before)
            print(f"{action} {name} ({size:,} bytes)")


def main(argv: list[str] | None = None) -> int:
    if sys.stdout.encoding and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
        sys.stderr.reconfigure(errors="backslashreplace")
    args = parser().parse_args(argv)
    try:
        with open_wiki(args.wiki, args.state_dir) as wiki:
            if args.command == "import":
                plan_id, plan = wiki.save_plan(args.paths, args.source)
                summarize(plan)
                if plan_id is None:
                    print("Everything is up to date.")
                else:
                    print(f"Plan {plan_id} saved. Use show {plan_id} to review, then apply {plan_id} to approve.")
            elif args.command == "show":
                show(wiki.get_plan(args.plan))
            elif args.command == "apply":
                action = wiki.apply(args.plan)
                print(f"Applied plan {args.plan} as import {action}.")
            elif args.command == "undo":
                print(f"Undid import {wiki.undo()}.")
            elif args.command == "sources":
                state = wiki.snapshot()
                rows = [dict(
                    origin, sha256=state["documents"][origin["id"]]["sha256"]
                ) for origin in state["origins"].values()]
                print(json.dumps(rows, ensure_ascii=False, indent=2))
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Doc2Wiki: {exc}", file=sys.stderr)
        return 1
    return 0
