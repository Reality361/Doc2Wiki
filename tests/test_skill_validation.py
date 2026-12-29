import json
from pathlib import Path
import subprocess
import sys

import pytest

from doc2wiki.conversion import Conversion
from doc2wiki.store import open_wiki
from doc2wiki import wiki as conversion_entry


VALIDATOR = (
    Path(__file__).resolve().parents[1] / ".agents" / "skills"
    / "knowledge-ingestion" / "scripts" / "validate_wiki.py"
)


@pytest.fixture
def export(tmp_path, monkeypatch):
    def convert(data, extension):
        return Conversion(data.decode(), {"image.png": b"fixture"})

    monkeypatch.setattr(conversion_entry, "convert", convert)
    first, second = tmp_path / "a.docx", tmp_path / "b.pdf"
    first.write_text("[Related](b.pdf)", encoding="utf-8")
    second.write_text("Second source", encoding="utf-8")
    root = tmp_path / "知识库 [review]"
    with open_wiki(root, tmp_path / "local") as wiki:
        plan, _ = wiki.save_plan([first, second], "")
        wiki.apply(plan)
    return root


def check(root):
    process = subprocess.run(
        [sys.executable, str(VALIDATOR), str(root), "--json"],
        capture_output=True, text=True, check=False, timeout=15,
    )
    return process.returncode, json.loads(process.stdout)


def test_validator_accepts_export_without_private_state(export):
    code, report = check(export)
    assert code == 0
    assert report == {"ok": True, "documents": 2, "assets": 2, "errors": []}


def test_validator_reports_missing_image_and_dangling_reference(export):
    manifest = export / "sources.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    first = next(item for item in data["documents"] if item["format"] == "docx")
    (export / first["assets"][0]).unlink()
    first["references"] = ["retired-id"]
    manifest.write_text(json.dumps(data), encoding="utf-8")
    code, report = check(export)
    assert (code, report["ok"]) == (1, False)
    assert any("invalid asset" in error for error in report["errors"])
    assert any("missing document ID" in error for error in report["errors"])


def test_validator_refuses_path_traversal(export):
    (export.parent / "outside.md").write_text("Outside", encoding="utf-8")
    manifest = export / "sources.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["documents"][0]["note"] = "../outside.md"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    code, report = check(export)
    assert code == 1
    assert any("outside its expected export directory" in error for error in report["errors"])
