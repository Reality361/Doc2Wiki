# Doc2Wiki

**An Agent Skill for importing local documents into Markdown knowledge bases.**

Use [`knowledge-ingestion`](.agents/skills/knowledge-ingestion/SKILL.md) to turn PDF, Word, and PowerPoint files into Markdown notes, images, a browsable index, and source records. The agent previews the proposed changes, applies the reviewed plan when authorized, and validates the generated wiki. Doc2Wiki keeps the original files in place and can undo the latest import.

## Quick start with the Agent Skill

1. [Install Doc2Wiki](#install-doc2wiki) and open this checkout as a Codex workspace.
2. Invoke `$knowledge-ingestion` with your source folder and wiki destination. For example:

   > Use $knowledge-ingestion to preview an import from `D:\Research\Originals` into `D:\Knowledge\Imported`. Show me the proposed changes and conversion warnings before applying the plan.

3. Review the proposed changes and approve the plan when ready. After applying it, the agent checks the index, notes, assets, and source records, then reports the result.

Clients that support the [Agent Skills specification](https://agentskills.io/specification) can load the [`knowledge-ingestion` folder](.agents/skills/knowledge-ingestion) from their configured skills directory. See the [skill workflow](.agents/skills/knowledge-ingestion/references/workflow.md) for plan review, validation, and recovery.

![Doc2Wiki workflow showing local documents entering a review step and approved files going to a Markdown wiki](docs/workflow.png)

## Use the CLI directly

The CLI runs the same import workflow from a terminal or script.

### Install Doc2Wiki

Python 3.10 or newer. From the checkout in Windows PowerShell 5.1 or later:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
```

On macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/python -m pip install .`.

### Preview, apply, and undo an import

```powershell
.\.venv\Scripts\doc2wiki.exe --wiki '.\wiki' import 'D:\Research\Originals' --source 'Research library'
.\.venv\Scripts\doc2wiki.exe --wiki '.\wiki' show 1
.\.venv\Scripts\doc2wiki.exe --wiki '.\wiki' apply 1
.\.venv\Scripts\doc2wiki.exe --wiki '.\wiki' undo
```

Replace the source path and use the plan number printed by the import command. On macOS or Linux, use `.venv/bin/doc2wiki`. Paths may contain spaces, non-ASCII characters and brackets. Use one or more files or directories per import.

| Command | What it does |
| --- | --- |
| `import PATH ...` | Scans directories recursively, converts changed documents and saves a local plan. |
| `show PLAN` | Shows Markdown and JSON diffs, proposed image file changes and conversion notes. |
| `apply PLAN` | Approves a plan after rechecking the originals and affected outputs. |
| `undo` | Restores the latest import's previous files and provenance records. |
| `sources` | Prints the private original paths, source labels and SHA-256 hashes. |

Use the same `--wiki` and optional `--state-dir` on each command. Use a dedicated subdirectory when importing into an existing wiki, so its index and source manifest have a clear owner.

To check an existing export from the checkout, run the read-only validator.

```powershell
python .agents/skills/knowledge-ingestion/scripts/validate_wiki.py '.\wiki' --json
```

## What the wiki contains

```text
wiki/
├── index.md
├── notes/
│   └── document-4a7d0ef19bdc.md
├── assets/
│   └── document-4a7d0ef19bdc/
│       └── image-001.png
└── sources.json
```

- **Incremental import.** Rerun the same command after editing a source. Identical bytes share a note and retain separate original paths. When a file is the only source of a note, updates typically keep its existing permalink. A missing file is left in the wiki until an explicit undo removes its import.
- **Traceable exports.** Each note links to the manifest, which records its identifier, format, hash, assets and conversion time. When an explicit local document hyperlink resolves to another imported source, the index and manifest record the cross-reference. Links in the converted body retain their original destinations.
- **Review and recovery.** Apply rejects stale plans and conflicting changes. Undo proceeds newest first and protects hand edits. An interrupted file write is rolled back on the next command when affected files still match the journal. Keep hand-written summaries in separate pages and link to generated notes.
- **Local provenance.** Original documents stay where you place them. SQLite holds original paths, provenance labels, pending plans and undo history under `%LOCALAPPDATA%\Doc2Wiki` on Windows or `$XDG_STATE_HOME/doc2wiki` (default `~/.local/state/doc2wiki`) on macOS and Linux. Back up this local state if you need to retain provenance and undo history.

For Git sync, put the generated wiki in your knowledge-base repository and keep the source directory and SQLite state outside it. Review exported text, titles, image files, hyperlinks and hashes before staging: they can identify or contain private material. Git operations are performed separately.

## Conversion fidelity

Doc2Wiki uses [Microsoft MarkItDown](https://github.com/microsoft/markitdown) for document conversion. It extracts supported embedded Office images and PDF images into local assets and adds detected PDF tables with page numbers. Word and PowerPoint text and tables follow MarkItDown's output. Office images are grouped after the text, and detected PDF tables can repeat text already in the note. The CLI runs locally after installation. Scanned text, complex layout, charts, formulas and unusual embedded media may require review against the original.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pip install '.[test]'
.\.venv\Scripts\python.exe -m pytest
```
