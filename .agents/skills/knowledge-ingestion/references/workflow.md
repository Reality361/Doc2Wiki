# Doc2Wiki workflow

## Find the CLI

Run `doc2wiki --version`. If the executable is unavailable, use the Python environment where the project is installed. From the Doc2Wiki checkout, the README explains how to install it in a local virtual environment. On Windows PowerShell, `.\.venv\Scripts\python.exe -m doc2wiki` is equivalent to the installed `doc2wiki` executable. Keep using the same wiki path and optional `--state-dir` on every CLI call.

## Preview and apply

Replace the example paths and use the exact plan number reported by `import`. Pass each path as its own argument. The global `--wiki` and, if used, `--state-dir` flags go before the subcommand.

```powershell
doc2wiki --wiki 'D:\Knowledge\Imported' import 'D:\Local Originals\Briefing.pdf' --source 'Editorial archive'
doc2wiki --wiki 'D:\Knowledge\Imported' show 1
doc2wiki --wiki 'D:\Knowledge\Imported' apply 1
python '<skill-directory>/scripts/validate_wiki.py' 'D:\Knowledge\Imported' --json
```

`--source` is optional and stored privately. Use `import -- 'PATH'` when a path begins with a hyphen, with any `--source` flag placed before `--`. Multiple paths may be supplied. Preview saves the plan and converted data to the private state, so place custom state outside the wiki and any synced folders. If a previous process was interrupted, the CLI may recover its pending writes before it handles the next command. Use the standalone validator for an inspection that cannot trigger recovery.

`show` reports diffs for Markdown and JSON plus a list of binary asset changes. The plan is bound to its source bytes and wiki revision. Keep the plan number with the chosen target. If a plan becomes stale, review the replacement before applying it. If an output conflict is reported, preserve the existing file and surface the conflict.

## Verify and recover

The validator checks `sources.json` schema version 1, source IDs and hashes, index links, note and image paths, references between records, and note backlinks. Exit 0 means the export passed these checks. Exit 1 means the export is missing or inconsistent. It checks structure and links. Compare the source separately for text fidelity, reading order, OCR, table layout, formulas, or missing media.

Use `doc2wiki --wiki '<wiki>' sources` only when private original paths and labels are needed. A requested `doc2wiki --wiki '<wiki>' undo` targets the most recently applied import. Verify which import will be affected from available receipts before running it. After undo, validate the remaining export. If the first import was undone, check that its generated files are absent.
