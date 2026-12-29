import json

import pytest

from doc2wiki import wiki as conversion_entry
from doc2wiki.cli import main
from doc2wiki.conversion import Conversion
from doc2wiki.store import Conflict, open_wiki, pack


@pytest.fixture
def setup(tmp_path, monkeypatch):
    source = tmp_path / "本地 资料 [A] & B"
    source.mkdir()
    root = tmp_path / "笔记库 [wiki]"
    private = tmp_path / "private"

    def convert(payload, extension):
        body = payload.decode()
        return Conversion(body, {"image-001.png": payload})

    monkeypatch.setattr(conversion_entry, "convert", convert)
    return source, root, private


def make_file(folder, name, data):
    path = folder / name
    path.write_text(data, encoding="utf-8")
    return path


def manifest(root):
    return json.loads((root / "sources.json").read_text(encoding="utf-8"))["documents"]


def test_batch_duplicate_and_private_provenance(setup, capsys):
    source, root, private = setup
    first = make_file(source, "主文档 [1].docx", "First\n\n[Related](B.pptx)")
    make_file(source, "duplicate.docx", first.read_text(encoding="utf-8"))
    make_file(source, "B.pptx", "Related")
    cmd = ["--wiki", str(root), "--state-dir", str(private)]
    assert main([*cmd, "import", str(source), "--source", "私有附件"]) == 0
    assert "duplicate" in capsys.readouterr().out
    assert not root.exists()
    assert main([*cmd, "show", "1"]) == 0
    assert "+First" in capsys.readouterr().out
    assert main([*cmd, "apply", "1"]) == 0
    docs = manifest(root)
    assert len(docs) == 2
    primary = next(doc for doc in docs if doc["format"] == "docx")
    assert primary["references"] == [next(doc["id"] for doc in docs if doc["format"] == "pptx")]
    assert (root / primary["assets"][0]).exists()
    assert "References" in (root / "index.md").read_text(encoding="utf-8")
    assert str(source) not in (root / "sources.json").read_text(encoding="utf-8")
    capsys.readouterr()
    assert main([*cmd, "sources"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 3
    assert main([*cmd, "import", str(source), "--source", "私有附件"]) == 0
    assert "Everything is up to date" in capsys.readouterr().out


def test_update_preserves_permalink_and_undo_restores_previous_bytes(setup):
    source, root, private = setup
    path = make_file(source, "Notes.docx", "stage 1")
    with open_wiki(root, private) as wiki:
        initial, _ = wiki.save_plan([path], "")
        wiki.apply(initial)
        note_path = root / manifest(root)[0]["note"]
        before = note_path.read_bytes()
        make_file(source, path.name, "stage 2")
        updated, _ = wiki.save_plan([path], "")
        wiki.apply(updated)
        assert note_path == root / manifest(root)[0]["note"]
        assert b"stage 2" in note_path.read_bytes()
        wiki.undo()
        assert note_path.read_bytes() == before
        assert path.read_text() == "stage 2"
        wiki.undo()
        assert not note_path.exists()
        assert not (root / "sources.json").exists()


def test_stale_plan_and_changed_original_are_rejected(setup):
    source, root, private = setup
    path = make_file(source, "Notes.docx", "stage 1")
    with open_wiki(root, private) as wiki:
        first, _ = wiki.save_plan([path], "")
        second, _ = wiki.save_plan([path], "")
        make_file(source, path.name, "changed")
        with pytest.raises(Conflict, match="Source changed"):
            wiki.apply(first)
        assert not root.exists()
        make_file(source, path.name, "stage 1")
        wiki.apply(first)
        with pytest.raises(Conflict, match="stale"):
            wiki.apply(second)


def test_conflicting_files_are_preserved(setup):
    source, root, private = setup
    path = make_file(source, "Notes.docx", "stage 1")
    root.mkdir()
    index = make_file(root, "index.md", "My index")
    with open_wiki(root, private) as wiki:
        with pytest.raises(Conflict, match="was modified"):
            wiki.save_plan([path], "")
        assert index.read_text() == "My index"
        index.unlink()
        plan, _ = wiki.save_plan([path], "")
        index.write_text("Created after preview")
        with pytest.raises(Conflict, match="was modified"):
            wiki.apply(plan)
        assert index.read_text() == "Created after preview"
        index.unlink()
        wiki.apply(plan)
        note = root / manifest(root)[0]["note"]
        note.write_text("Manual edit")
        with pytest.raises(Conflict, match="was modified"):
            wiki.undo()
        assert note.read_text() == "Manual edit"
        assert index.exists()


def test_rolls_back_partially_written_import_after_restart(setup):
    source, root, private = setup
    path = make_file(source, "Notes.docx", "stage 1")
    with open_wiki(root, private) as wiki:
        plan_id, plan = wiki.save_plan([path], "")
        with wiki.db:
            journal = {"before": plan["before_files"], "after": plan["changes"]}
            wiki.db.execute("INSERT INTO pending VALUES (1, ?)", (pack(journal),))
        index = plan["changes"]["index.md"]
        wiki.write("index.md", index, None)
        assert (root / "index.md").is_file()
    with open_wiki(root, private) as wiki:
        assert not (root / "index.md").exists()
        assert wiki.snapshot()["revision"] == 0
        wiki.apply(plan_id)
        assert (root / "index.md").read_bytes() == index


def test_duplicate_origin_can_diverge_and_rejoin(setup):
    source, root, private = setup
    primary = make_file(source, "A.docx", "one")
    duplicate = make_file(source, "B.docx", "one")
    with open_wiki(root, private) as wiki:
        first, _ = wiki.save_plan([source], "")
        wiki.apply(first)
        original_note = root / manifest(root)[0]["note"]
        make_file(source, duplicate.name, "two")
        second, _ = wiki.save_plan([duplicate], "")
        wiki.apply(second)
        assert len(manifest(root)) == 2
        assert b"one" in original_note.read_bytes()
        make_file(source, duplicate.name, primary.read_text())
        third, _ = wiki.save_plan([duplicate], "")
        wiki.apply(third)
        assert len(manifest(root)) == 1
        assert list((root / "notes").glob("*.md")) == [original_note]
        wiki.undo()
        assert len(manifest(root)) == 2
