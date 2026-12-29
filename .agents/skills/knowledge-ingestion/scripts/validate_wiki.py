"""Check a Doc2Wiki export without opening the private import database."""

import argparse
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path, PurePosixPath
import re
import sys


@dataclass
class Result:
    documents: int = 0
    assets: int = 0
    errors: list[str] = field(default_factory=list)


def export_path(root: Path, value: object, prefix: tuple[str, ...]) -> Path:
    if not isinstance(value, str) or any(char in value for char in ("\\", ":", "\0")):
        raise ValueError("expected a relative export path")
    relative = PurePosixPath(value)
    if (relative.is_absolute() or ".." in relative.parts or relative.as_posix() != value
            or relative.parts[:len(prefix)] != prefix or len(relative.parts) <= len(prefix)):
        raise ValueError("path is outside its expected export directory")
    target = root.joinpath(*relative.parts)
    if target.resolve() != target:
        raise ValueError("path contains a filesystem link")
    if not target.is_file():
        raise ValueError("file does not exist")
    return target


def read_metadata(root: Path, name: str) -> str:
    path = root / name
    if path.resolve() != path:
        raise ValueError(f"{name} contains a filesystem link")
    return path.read_text(encoding="utf-8")


def validate(root: Path) -> Result:
    result = Result()
    add_error = result.errors.append
    try:
        root = root.resolve()
        manifest = json.loads(read_metadata(root, "sources.json"))
        index = read_metadata(root, "index.md")
    except (OSError, ValueError, RuntimeError) as exc:
        add_error(f"Cannot read wiki export: {exc}")
        return result

    if (not isinstance(manifest, dict) or type(manifest.get("schema")) is not int
            or manifest["schema"] != 1 or not isinstance(manifest.get("documents"), list)):
        add_error("sources.json must contain schema 1 and a documents array.")
        return result
    if "](sources.json)" not in index:
        add_error("index.md is missing its source manifest link.")

    ids, hashes, notes, assets = set(), set(), set(), set()
    references = []
    for number, document in enumerate(manifest["documents"], 1):
        if not isinstance(document, dict):
            add_error(f"Document {number} must be an object.")
            continue
        result.documents += 1
        identifier = document.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", identifier):
            add_error(f"Document {number} has an invalid ID.")
            continue
        if identifier in ids:
            add_error(f"Duplicate ID: {identifier}.")
        ids.add(identifier)

        checksum = document.get("sha256")
        if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
            add_error(f"{identifier}: invalid SHA-256.")
        elif checksum in hashes:
            add_error(f"{identifier}: duplicate source SHA-256.")
        else:
            hashes.add(checksum)
        if document.get("format") not in ("pdf", "docx", "pptx"):
            add_error(f"{identifier}: invalid document format.")

        note = document.get("note")
        body = None
        try:
            path = export_path(root, note, ("notes",))
            if path.suffix != ".md" or note in notes:
                raise ValueError("expected a unique Markdown note")
            notes.add(note)
            body = path.read_text(encoding="utf-8")
            if f"]({note})" not in index:
                add_error(f"{identifier}: note is missing from index.md.")
            if "](../sources.json)" not in body:
                add_error(f"{identifier}: note has no source manifest backlink.")
        except (OSError, ValueError, RuntimeError) as exc:
            add_error(f"{identifier}: invalid note ({exc}).")

        listed_assets = document.get("assets")
        if not isinstance(listed_assets, list):
            add_error(f"{identifier}: assets must be an array.")
        else:
            for position, asset in enumerate(listed_assets, 1):
                try:
                    export_path(root, asset, ("assets", identifier))
                    if asset in assets:
                        raise ValueError("duplicate asset")
                    assets.add(asset)
                    if body is not None and f"](../{asset})" not in body:
                        add_error(f"{identifier}: asset {position} is missing from the note.")
                except (OSError, ValueError, RuntimeError) as exc:
                    add_error(f"{identifier}: invalid asset {position} ({exc}).")

        outgoing = document.get("references")
        if not isinstance(outgoing, list) or any(not isinstance(ref, str) for ref in outgoing):
            add_error(f"{identifier}: references must be an array of IDs.")
        else:
            references.append((identifier, outgoing))

    for identifier, outgoing in references:
        if len(set(outgoing)) != len(outgoing) or identifier in outgoing:
            add_error(f"{identifier}: duplicate or self reference.")
        if any(ref not in ids for ref in outgoing):
            add_error(f"{identifier}: reference to a missing document ID.")
    result.assets = len(assets)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wiki", type=Path, help="Doc2Wiki export directory")
    parser.add_argument("--json", action="store_true", help="Emit a JSON result")
    args = parser.parse_args(argv)
    result = validate(args.wiki)
    if args.json:
        print(json.dumps({"ok": not result.errors, **asdict(result)}))
    elif result.errors:
        for message in result.errors:
            print(message, file=sys.stderr)
    else:
        print(f"Validated {result.documents} document(s) and {result.assets} asset(s).")
    return int(bool(result.errors))


if __name__ == "__main__":
    raise SystemExit(main())
