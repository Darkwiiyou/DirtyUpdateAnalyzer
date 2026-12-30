# Updating a mod with DirtyUpdateAnalyzer 1.4

The Windows package contains two executables. Use **DirtyUpdateAnalyzer.exe** for the desktop and **DirtTownUpdateAnalyzer.exe** for scripts. Open PowerShell in the extracted folder. The scanner reads local inputs, keeps review notes in the report and never edits your mod or starts the game.

## Try it without a game

```powershell
$a = '.\DirtTownUpdateAnalyzer.exe'
$trial = & $a practice --out .\Trial | ConvertFrom-Json
$command = $trial.command
$result = & $a @command | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'Scan failed' }
$r = $result.report
& $a status --index $r
& $a next --index $r
& $a brief --index $r --kind overrides
& $a brief --index $r --kind source --query reader.lua
& $a history --index .\Trial\history
```

Use a new folder for each trial. The generated packs contain one invented control setting. The game changes steering response from 1 to 2. The override still supplies 1 and also changes the brake. Keep the brake edit and restore the new steering value. The Lua reader on line 1 mentions only the field. Compare your results with `expected.json`. The history directory contains a separate simulated unresolved watch. No real game or loader is part of the exercise.

## Set up a project

```powershell
$a = '.\DirtTownUpdateAnalyzer.exe'
$scan = & $a update --game 'D:\Games\Dirt Town' --accepted 'D:\Scans\LastGood' --same-branch --project 'D:\Mods\MyMod' --out 'D:\Scans' --json | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'Review the JSON error' }
$r = $scan.report
& $a status --index $r
& $a brief --index $r --kind tasks --severity blocker --limit 3
& $a next --index $r
```

`--accepted` explicitly selects the last working game or saved scan for this run. It is an alias for a user-selected baseline and does not promote anything. `--same-branch` filters automatic history and bundled pins and rejects an explicit mismatch or unknown branch. Omit it for intentional branch transitions. The report records cross-branch warnings. Supply `--watch` with a full explicit baseline to compare native sites. Rescan the old game with 1.4 for entry-register and array evidence.

`--source` reads source only. `--mod` supplies a package or override root. The scanner recognizes common repository roots with source directories and indexes their code separately. If a checkout also has an installed payload, point `--mod` directly at it. Source scanning recognizes literal field names, build checks, named watch locations and SDK calls. It labels possible reads, writes and comments. It can miss aliases and generated names. Matches on a common word need review.

A plain project directory works. To describe a project, put `update-project.json` in it or pass the file path. All paths in the manifest are relative to its directory and stay inside it. CLI watch and catalog arguments take precedence. The following example uses placeholder names.

```json
{
  "schema": "dirttown.project/1",
  "name": "Fleet tuning",
  "revision": "my-last-good-commit",
  "sources": ["src"],
  "mods": ["package"],
  "watch": "watch.json",
  "loader": {"sdk": "5", "versions": ["4.1.7", "4.1.8"]},
  "dependencies": [
    {"id": "steering", "kind": "field", "asset": "machines/rig.toml", "field": "controls.steering_response", "symbol": "steering_response"},
    {"id": "axles", "kind": "array", "watch": "axle reader", "symbol": "axles", "width": 4, "owner": "chassis", "type": "record", "stride": 32, "count": "axle_count", "capacity": "axle_capacity", "test": "Check two indices and reject the first invalid one."},
    {"id": "station", "kind": "routine", "watch": "station lookup", "calling_convention": "Windows x64", "arguments": ["site", "id"]},
    {"id": "water", "kind": "sdk", "symbol": "terrain.water", "units": "project-defined"}
  ]
}
```

Each watch name points to one entry in `watch.json`, which contains `sha256` for the old executable and an `addresses` object mapping names to old RVAs. For a field use the first encoded operand byte. The project describes expectations. Validate owner, stride, count versus end pointer, capacity and the calling convention independently. Compare both access records. The scanner records observed argument registers and stack slots in the first straight-line block, bounded to 48 instructions. Nearby scale, shift and multiply operations suggest possible stride or count changes. These are local observations. Unwind fragments, compiler optimizations, RBP reuse, and inlining can mislead. A reciprocal caller lead needs at least eight paired callers and 80% overlap on both sides with a unique eligible candidate.

## Resume one task

```powershell
$t = (& $a next --index $r | ConvertFrom-Json).rows[0].task
& $a explain --index $r --task $t.id
& $a verify --index $r --task $t.id
& $a verify --index $r --task $t.id --outcome deferred --note 'Need the second reader and loaded-site test.'
& $a next --index $r
```

Use the ID within the same report or its numbered position. If there is just one task list under the default Reports folder, the four review commands accept an omitted index. Decisions are `reviewed`, `deferred`, `failed` and `open`. The last two keep the task in the queue. A decision requires a note. Optionally supply a local file with `--evidence` to record its SHA-256. Review notes are human claims and do not validate gameplay. Blockers cannot be marked reviewed. Check `status` for deferred work. After any source change rerun the scan. `verify` checks indexed source fingerprints and does not execute tests or inspect a live process.

## Bounded evidence and history

- Pages use ASCII JSON, 8192 bytes by default. Keep the same query, order, report and byte budget on subsequent pages. Pass `--cursor` or `--offset` with `next_offset` until null. The minimum is 1024 bytes. Large arrays split by `portion` and zero-based `first`. For oversized scalar records, concatenate `fragment` at `char_offset` up to `chars` and parse that JSON. Use `--json` for machine-readable errors and scan progress on stderr. Exit 2 indicates an input or query error.
- `brief --index REPORT --kind SECTION` reads a local SQLite index. Use `status` to enumerate sections, including conflicts, missing references, tasks, logs and captures. Exact filters include `--status`, `--severity`, `--feature`, `--asset`, `--role` and `--method`. `--query` is a substring. Evidence IDs use a section name and zero-based row number. Consult the original manifest for dependency IDs. Reports made before 1.4 retain basic queries. Rescan for new evidence and task support.
- `timeline --index REPORTS` lists build pairs. `history --index REPORTS --query NAME` follows watch results across reports. Compare both hashes and the project revision before combining observations. `complete` is the legacy full-inventory flag. Inspect `coverage` separately for comparison scope, requested inputs and verification.
- `brief --index REPORT --kind loader` distinguishes the installed DLL digest from the version marker, the catalog and remote archive digests. `--check-loader` opts in to GitHub release metadata. Use `--catalog PATH` to extend offline pins. See the packaged builds.json or tools/inspector/builds.json. Each new build needs the exact EXE and pack digests. A loader can inherit earlier claims and list SDK changes and reported tests. Keep each source URL. A local build with an unfamiliar digest remains unknown even if its marker matches a release.
- `share --index REPORT` returns allowlisted aggregate counts and numeric builds. Review before sending. Never upload raw reports, snapshots, saved games, logs, project watch files, database files or the progress file.

## Verify the tool

Schemas in [schemas](schemas) describe the project, report, tasks, progress, catalog, watch, benchmark reference, page, error and scan response. Use Python 3.12 on Windows and the pinned wheels.

```powershell
python -m pip install --only-binary=:all: --require-hashes -r requirements-build.txt -r requirements-test.txt
python -B -m unittest discover -s tests
python -B build_community.py
python -B tests/check_packages.py
```

Run `benchmark --index REPORT --truth independent.json` only after producing a watch report. The reference schema requires both executable hashes and a map of named sites. Each site contains the previous and expected target addresses as lowercase hex, the old and expected values as lowercase hex and the expected width in bytes. For a routine use null values and width. Keep the reference separate from the input project. Score changed and unchanged values separately. The benchmark compares addresses, widths and values with a profile. It cannot establish behavior. For a blind model trial withhold the reference and completed sources, record wrong edits, missed dependencies, justified deferrals, interventions and response bytes, then verify the resulting mod on a disposable installation.
