"""Build a reviewable wiki snapshot from a batch of local sources."""

from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from os import path as ospath
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from .conversion import FORMATS, convert


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def path_key(path: Path) -> str:
    return ospath.normcase(str(path.resolve()))


def collect(inputs: list[Path]) -> list[Path]:
    files = {}
    for path in inputs:
        if path.is_dir():
            candidates = path.rglob("*")
        elif path.is_file() and path.suffix.lower() in FORMATS:
            candidates = [path]
        else:
            raise ValueError(f"Not a directory or supported document: {path}")
        for candidate in candidates:
            if candidate.suffix.lower() in FORMATS and candidate.is_file():
                files[path_key(candidate)] = candidate.resolve()
    if not files:
        raise ValueError("No PDF, DOCX or PPTX files found.")
    return [files[key] for key in sorted(files)]


def build_plan(wiki, inputs: list[Path], label: str) -> dict:
    current = wiki.snapshot()
    proposed = deepcopy(current)
    documents, origins = proposed["documents"], proposed["origins"]
    input_hashes, generated, events = {}, {}, []

    for path in collect(inputs):
        raw = path.read_bytes()
        checksum = digest(raw)
        key = path_key(path)
        input_hashes[str(path)] = checksum
        prior = origins.get(key)
        if prior and documents[prior["id"]]["sha256"] == checksum and prior["label"] == label:
            events.append({"action": "unchanged", "path": str(path)})
            continue

        matching = next((entry for entry in documents.values() if entry["sha256"] == checksum), None)
        previous_id = prior["id"] if prior else None
        reusable = previous_id and sum(item["id"] == previous_id for item in origins.values()) == 1
        if matching:
            document_id = matching["id"]
            action = "metadata" if document_id == previous_id else "duplicate"
            warnings = matching["warnings"]
        else:
            if reusable:
                document_id = previous_id
            else:
                slug = re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")[:44]
                document_id = f"{slug or 'document'}-{checksum[:12]}"
                if document_id in documents:
                    document_id += f"-{uuid4().hex[:8]}"
            try:
                result = convert(raw, path.suffix.lower())
            except Exception as exc:
                raise ValueError(f"Could not convert {path}: {exc}") from exc
            warnings = result.warnings
            asset_paths = [f"assets/{document_id}/{name}" for name in sorted(result.assets)]
            note_path = f"notes/{document_id}.md"
            documents[document_id] = {
                "id": document_id,
                "title": path.stem,
                "sha256": checksum,
                "format": path.suffix.lower()[1:],
                "converted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "note": note_path,
                "assets": asset_paths,
                "warnings": warnings,
                "raw_references": sorted(result.references | markdown_links(result.markdown)),
            }
            generated[note_path] = make_note(documents[document_id], result.markdown)
            for asset_path in asset_paths:
                generated[asset_path] = result.assets[asset_path.rsplit("/", 1)[-1]]
            action = "update" if previous_id else "add"

        origins[key] = {"id": document_id, "path": str(path), "label": label}
        events.append({"action": action, "path": str(path), "id": document_id, "warnings": warnings})

    active = {origin["id"] for origin in origins.values()}
    proposed["documents"] = {key: value for key, value in documents.items() if key in active}
    outputs = {
        path
        for document in proposed["documents"].values()
        for path in [document["note"], *document["assets"]]
    }
    generated = {path: data for path, data in generated.items() if path in outputs}
    if proposed["origins"] != current["origins"] or proposed["documents"] != current["documents"]:
        generated.update(exports(proposed))
        outputs.update({"index.md", "sources.json"})
    else:
        outputs.update(current["files"])

    changes = {}
    for path in sorted(set(current["files"]) | set(generated)):
        if path in generated and digest(generated[path]) != current["files"].get(path):
            changes[path] = generated[path]
        elif path not in outputs:
            changes[path] = None

    for path, data in changes.items():
        if data is None:
            del proposed["files"][path]
        else:
            proposed["files"][path] = digest(data)

    return {
        "revision": current["revision"],
        "after": proposed,
        "changes": changes,
        "inputs": input_hashes,
        "events": events,
    }


def markdown_links(markdown: str) -> set[str]:
    from markdown_it import MarkdownIt

    return {
        child.attrGet("href")
        for token in MarkdownIt().parse(markdown)
        for child in token.children or []
        if child.type == "link_open" and child.attrGet("href")
    }


def resolve_references(document: dict, origins: dict) -> list[str]:
    resolved = set()
    for origin in origins.values():
        if origin["id"] != document["id"]:
            continue
        for raw in document["raw_references"]:
            # Only compare local path spellings. No target is opened.
            if raw.startswith(("//", "\\\\")):
                continue
            try:
                url = urlsplit(raw)
            except ValueError:
                continue
            if url.netloc or url.scheme not in {"", "file"} or not url.path:
                continue
            candidate = unquote(url.path)
            if candidate.startswith("/") and re.match(r"^/[a-zA-Z]:/", candidate):
                candidate = candidate[1:]
            parent = Path(origin["path"]).parent
            lookup = ospath.normcase(ospath.abspath(parent / candidate))
            target = origins.get(lookup)
            if target and target["id"] != document["id"]:
                resolved.add(target["id"])
    return sorted(resolved)


def markdown_text(text: str) -> str:
    return re.sub(r"([\\\[\]*_<>])", r"\\\1", text.replace("\n", " ").replace("\r", " "))


def make_note(document: dict, body: str) -> bytes:
    lines = [
        f"# {markdown_text(document['title'])}",
        "",
        f"[Source record](../sources.json) · {document['id']}",
        "",
        body,
    ]
    if document["assets"]:
        lines.extend(["", "## Embedded images", ""])
        for path in document["assets"]:
            name = path.rsplit("/", 1)[-1]
            lines.append(f"![{name}](../{path})")
    return ("\n".join(lines).strip() + "\n").encode("utf-8")


def exports(snapshot: dict) -> dict[str, bytes]:
    from json import dumps

    documents = snapshot["documents"]
    lines = ["# Imported documents", ""]
    sources = []
    for document in sorted(documents.values(), key=lambda item: (item["title"].casefold(), item["id"])):
        item = {key: value for key, value in document.items() if key != "raw_references"}
        references = resolve_references(document, snapshot["origins"])
        item["references"] = references
        sources.append(item)
        lines.append(f"- [{markdown_text(item['title'])}]({item['note']}) · {item['format'].upper()}")
        if references:
            links = [
                f"[{markdown_text(documents[key]['title'])}]({documents[key]['note']})"
                for key in references
            ]
            lines.append("  - References " + ", ".join(links))
    lines.extend(["", "[Source records](sources.json)"])
    return {
        "index.md": ("\n".join(lines) + "\n").encode("utf-8"),
        "sources.json": (dumps({"schema": 1, "documents": sources}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    }
