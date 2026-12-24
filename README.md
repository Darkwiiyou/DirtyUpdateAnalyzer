# DirtyUpdateAnalyzer

> **Intended for Dirt Town mod updates only.** DirtyUpdateAnalyzer helps mod authors find what changed in a game patch, trace those changes to an existing mod, and decide what to update and retest.

The analyzer reads local files and writes a separate report. It leaves the game, mods and saves untouched. It does not launch the game, load plugins, patch the executable or apply fixes. You make the edit and verify it in game.

[Quick start](#quick-start) · [Check a mod](#check-a-mod) · [Read the report](#read-the-report) · [Native mods](#native-mods) · [Release checklist](#before-you-release-your-mod)

## Quick start

The Windows x64 package runs without Python, a mod loader or administrator access. Look for the `-win64.zip` asset on the [Releases page](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/releases). If no Windows asset is listed, a packaged build hasn't been published there yet. GitHub's **Download ZIP** contains the repository files.

1. Extract the entire Windows ZIP to a writable folder outside Dirt Town, such as `C:\Modding\DirtyUpdateAnalyzer`.
2. Double-click **Scan.cmd**. It looks for the Steam installation. If it picks the wrong copy, drag your game folder or `dirttown.exe` onto **Scan.cmd**.
3. When the local HTML report opens, check **Build details**. Confirm which game build was scanned, which build it was compared with and whether any inputs produced warnings.
4. Open **Assets** to see changed files or **Fields** to see individual settings. Filter by a filename or ID used by your mod. **Inventory** also includes unchanged assets.

**Keep the entire scan folder from the last build your mod worked on.** By default, reports are saved under `%LOCALAPPDATA%\DirtTownUpdateAnalyzer\Reports`. You can reopen `report.html` offline or use the folder for your next comparison.

### How the comparison works

A *baseline* is the older build you're comparing against. For a full scan, the analyzer fingerprints `dirttown.exe` and `data.pack`, indexes the game data and executable, and saves a reusable snapshot.

| Available baseline | What the analyzer uses |
| --- | --- |
| You specify `--baseline` | The previous game folder, saved scan folder or `snapshot.json.gz` you selected. This is the best choice when updating a particular mod. |
| You have earlier scans | The most recent complete scan in the same reports folder with a different executable or pack hash. |
| You have no suitable scan | The closest lower-numbered bundled reference, when available. These hashes can flag changes but lack old values and instruction context. |
| No baseline is available | An inventory of the current build. Keep it for the next patch. |

Automatic selection can cross Steam branches. If you switch between public and staging, check the build numbers before acting on a difference. For a repeatable comparison, choose the last working build explicitly.

## Check a mod

The double-click scan examines the game. To see how changes affect your mod, open PowerShell in the extracted analyzer folder and supply the mod's folder with `--mod`. Replace the three example paths below. Use an extracted mod folder containing its manifest or `override` directory.

```powershell
$a = '.\DirtTownUpdateAnalyzer.exe'
$game = 'D:\SteamLibrary\steamapps\common\Dirt Town'
$before = 'D:\Modding\Scans\LastWorkingBuild'
$mod = 'D:\Modding\DirtbikeTuning'

$report = (& $a update --game $game --baseline $before --mod $mod --open | Select-Object -Last 1)
if ($LASTEXITCODE) { throw 'Scan failed. Check the input paths and the error above.' }
```

The last line of a successful scan gives the report directory. The example stores it in `$report` for the commands below.

- **No previous scan?** Omit `--baseline $before` to use automatic selection. A three-way override comparison needs the previous game data or a saved snapshot.
- **Checking compatibility?** Start with your mod alone. Repeat `--mod` for other folders, or use `--installed-mods` to include folders under the game's `mods` directory.
- **Only updating data files?** Add `--assets-only` to skip executable analysis. Keep a full scan as your long-term baseline.

### How a dirtbike override can hide a patch

Suppose your mod changes landing behavior and ships a copy of `machines/dirtbike.toml`. When the game updates, your copy can keep an old setting you never meant to change. Here are two results from scanning an example mod against real staging4 builds.

| Field in `[dirtbike]` | Game 27601761 | Game 27634278 | Example mod | Overrides result |
| --- | ---: | ---: | ---: | --- |
| `air_lean_back_dps2` | 627 | 690 | 627 | Carries previous default |
| `crash_land` | 43.92 | 48.3 | 50 | Divergent edit |

The first row shows that the mod would keep the old lean setting. The second shows a value different from both game versions. If the only intended edit is `crash_land`, start with the new game file and reapply that edit. Review whether **50** still gives the behavior you want after the patch. Rescan the packaged mod, then test leaning and landing in game.

You can narrow the report to this example without rescanning. These commands use `$a` and `$report` from the PowerShell example above.

```powershell
& $a brief  --index $report --kind fields --query air_lean_back_dps2
& $a brief  --index $report --kind overrides --query air_lean_back_dps2
& $a search --index $report dirtbike --limit 5
& $a config --index $report air_lean_back_dps2
```

## Read the report

Sections appear when the scan has relevant data. Check **Build details** before interpreting an empty or missing section.

| Question | Where to look |
| --- | --- |
| Which game files changed? | **Assets** lists additions, removals and changes. **Fields** shows configuration changes. Full comparisons also separate translations, scripts, shaders and supported mesh metadata. |
| What uses this file or ID? | **Impact** follows references from changed assets to consumers. **References** and **Providers** help trace an ID back to a file and the game or mod that supplies it. |
| Where should I review my mod? | **Overrides** compares old game, new game and mod values. **Source** finds literal mentions of changed asset names in supported source and data files. Generated names and runtime registrations can escape a text search. |
| Could another mod interfere? | **Conflicts**, **Duplicate IDs** and **Unresolved references** highlight competing providers or missing links. Verify actual load order and in-game behavior separately. |
| Did a native dependency move? | **Functions**, **Operands**, **Patterns** and optional **Watch** results show possible matches across builds. |
| Does a reported problem match this build? | **Session evidence** summarizes optional captures, logs and dumps. Check the revision, run and tick before connecting an event to a report. |

### Native mods

For an existing native mod, use a full previous scan or game folder and the updated game. The analyzer compares function bytes, instruction sequences, referenced strings and neighboring calls. Compiler changes can split, merge or inline code. A similar function or a repeated numeric offset is only a lead.

<details>
<summary>Track a routine or field your mod already uses</summary>

Set `$a`, `$game` and `$before` as shown in [Check a mod](#check-a-mod). Create a local `watch.json`. Replace the placeholders with the **previous** executable's `target.sha256` from its `summary.json` and your mod's old relative virtual addresses (RVAs). Use addresses relative to the executable image, never absolute process addresses. For a field, use the first byte of the encoded operand.

```json
{
  "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "addresses": {
    "my config reader": "0x123456",
    "my field operand": "0x123459"
  }
}
```

```powershell
$tracked = (& $a update --game $game --baseline $before --watch .\watch.json | Select-Object -Last 1)
if ($LASTEXITCODE) { throw 'Check the baseline and watch file.' }
& $a brief --index $tracked --kind watch
```

Use a previous game folder or a full 1.1 scan with a matching executable hash. Bundled hashes and data-only scans lack the instruction detail needed here. To inspect a proposed target, run `& $a routine --index $tracked 0x123456`, replacing the example number with the new RVA.

Verify what the surrounding code reads, who owns the field, and whether its type or units changed. For example, a setting that once lived directly in a structure may now live behind a pointer. Check `possible_owner` and `owner_operand` before reusing an offset. Leave dependent features disabled until you verify the addresses. If the compiler folded a function into its caller, avoid treating the caller as a replacement entry point.

</details>

## Troubleshooting and automation

- **Missing changes?** Check the comparison mode and baseline. Use `& $a timeline` to list scans in the default reports folder. Use `--inventory` when you want a snapshot without a comparison.
- **Slow scan?** Full comparisons can take several minutes and more than 1 GB of memory. Let Steam finish updating first. Use `--out` to put reports in a writable folder outside your game, mods, saves and baseline.
- **Checking a loader.** The analyzer fingerprints the installed `version.dll` when present. Scans work offline by default. The optional `--check-loader` flag requests public release metadata for [Dirt Town Mod Loader](https://github.com/veilednet/DirtTownModLoader/releases) from GitHub. It does not upload your files. A version match does not establish that a plugin works with the new game build.
- **Matching a session.** Add `--capture` for a Ctrl+F8 mark ZIP, `--log` for a text log or `--dump` for an existing Windows minidump. These are optional. Detailed dump support depends on the game build.
- **Using scripts or assistants.** Read `summary.json` first. Check `comparison`, `complete` and `warnings`. Use `brief` for small slices of `changes.json`, passing each returned `next_offset` to `--offset` until it is `null`. Use `search` for definitions and references in `index.json`. Run `& $a update --help` for all scan options.

## Before you release your mod

- [ ] Confirm the target branch, executable and pack fingerprints against the build you intend to support.
- [ ] Review changed defaults, deliberate overrides and any unresolved dependencies.
- [ ] Test the packaged mod on a disposable site with a separate profile. Reproduce the affected action, then save, reload and repeat it.
- [ ] Test alongside the other mods you support. Record the game build, loader version if applicable, and what you actually tested.

**Keep reports private.** Snapshots, logs, dumps, watch lists and HTML reports can contain local paths, account IDs, game data and mod source. Share only a redacted excerpt needed to explain a problem. Keep raw reports, game files and saves out of public repositories.
