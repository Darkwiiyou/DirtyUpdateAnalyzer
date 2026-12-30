# DirtyUpdateAnalyzer

**Version 1.4.1** adds a [guided workflow](WORKFLOW.md) for mod and loader authors. Try `DirtTownUpdateAnalyzer.exe practice --out Trial` without a game. Use `update --project`, then `status`, `next`, `explain` and `verify` for a real project. See [agent instructions](AGENTS.md) and [JSON schemas](schemas).

> **Intended for Dirt Town mod updates only.** DirtyUpdateAnalyzer helps mod authors find what changed in a game patch, trace those changes to an existing mod, and decide what to update and retest.

The [MIT License](LICENSE) permits reuse of DirtyUpdateAnalyzer in other projects. Dirt Town mod updates are the intended use. The DIGP reader retains [MasterKnack’s MIT notice](tools/inspector/LICENSE-MasterKnack.txt). See [third-party notices](THIRD_PARTY_NOTICES.txt) for the Windows runtime, decoder and other credits.

[Download Windows x64](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/releases/download/v1.4.1/DirtTownUpdateAnalyzer-1.4.1-win64.zip) · [Reports only](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/releases/download/v1.4.1/DirtTownUpdateAnalyzer-1.4.1-reports.zip) · [Build from source](COMMUNITY.md#build-from-the-source-zip)

**Version 1.4.1 was built by [GitHub Actions](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/actions/workflows/build.yml).** The [immutable release](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/releases/tag/v1.4.1) shows a SHA-256 digest beside each download. [Verify the build attestation](COMMUNITY.md#verify-a-github-actions-build) for each ZIP and both executables with GitHub CLI. The executables remain unsigned by Windows Authenticode.

The analyzer reads local files and writes a separate report. It leaves the game, mods and saves untouched. It does not launch the game, load plugins, patch the executable or apply fixes. You make the edit and verify it in game.

[Quick start](#quick-start) · [Presets](#choose-a-scan-preset) · [Check a mod](#check-a-mod) · [Read the report](#read-the-report) · [Native mods](#native-mods) · [Release checklist](#before-you-release-your-mod)

## Explore the last two staging4 updates

Open either HTML file in **ExampleReports** from the extracted package. The separate `-reports.zip` contains just these two offline reports. You can read and search them without launching the analyzer or installing the game.

| Update | Changed assets | Configuration differences |
|---|---:|---:|
| 27535554 → 27601761 | 31 | 56 |
| 27601761 → 27634278 | 31 | 18 |

Try **Fields** and search for `air_lean_back_dps2` in both reports. The first update adds the setting at **627**. The second changes it to **690**. A mod carrying forward 627 can hide the newer default. Search **Impact** for `dirtbike` to trace related assets.

These are historical comparisons for reading. They omit local paths, session evidence, private watch lists, raw game text and executable contents. They stay outside your scan history and cannot be selected as baselines. For your next patch, keep your own complete scan folder.

## Quick start

The Windows x64 package runs without PowerShell, Python, a mod loader or administrator access. Choose the `-win64.zip` asset on the [Releases page](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/releases). GitHub's **Download ZIP** contains the repository source.

1. Extract the entire Windows ZIP to a writable folder outside Dirt Town, such as `C:\Modding\DirtyUpdateAnalyzer`.
2. Keep both executables together. Double-click **DirtyUpdateAnalyzer.exe**. Choose **Save a pre-update baseline** for a full inventory before a patch or **Game already updated** for automatic comparison. Leave **Current game** blank for Steam discovery, then choose **Review builds** and **Run scan**.
3. When the local HTML report opens, check **Build details**. Confirm which game build was scanned, which build it was compared with and whether any inputs produced warnings.
4. Open **Assets** to see changed files or **Fields** to see individual settings. Filter by a filename or ID used by your mod. **Inventory** also includes unchanged assets.

**Keep the entire scan folder from the last build your mod worked on.** The app saves each scan in a new folder under `Reports` beside the executables. Change the destination under **Save reports in** if needed. On the **Reports** tab, select a scan and choose **Use as baseline** for your next comparison. **Earlier reports** opens the old 1.1 location at `%LOCALAPPDATA%\DirtTownUpdateAnalyzer\Reports`. You can also reopen `report.html` offline.

### How the comparison works

A *baseline* is the older build you're comparing against. For a full scan, the analyzer fingerprints `dirttown.exe` and `data.pack`, indexes the game data and executable, and saves a reusable snapshot.

| Available baseline | What the analyzer uses |
| --- | --- |
| You specify `--baseline` | The previous game folder, saved scan folder or `snapshot.json.gz` you selected. This is the best choice when updating a particular mod. |
| You have earlier scans | The most recent complete scan in the same reports folder with a different executable or pack hash. |
| You have no suitable scan | The closest lower-numbered bundled reference, when available. These hashes can flag changes but lack old values and instruction context. |
| No baseline is available | An inventory of the current build. Keep it for the next patch. |

Automatic selection can cross Steam branches. If you switch between public and staging, check the build numbers before acting on a difference. For a repeatable comparison, choose the last working build explicitly. On the command line, use `--accepted` to name it and `--same-branch` to require a matching Steam branch.

## Choose a scan preset

Hover over a control for an explanation. Open **Help** to return to the first-run guide at any time.

| Preset | What it selects | When to use it |
|---|---|---|
| **Asset modder** | Game data and manually selected mods. Skips executable analysis and turns off installed mod folders. | Check a vehicle, recipe, texture, script or configuration override. |
| **Native DLL modder** | Full analysis with an explicit previous game or scan. Installed folders start off. | Compare code, review address changes and check a watch list. Use a full baseline. |
| **Comprehensive** | Full analysis with all folders under the game's `mods` directory plus any folders you added. | Investigate an update across several mods, then inspect **Conflicts** and **Duplicate IDs**. |
| **Custom settings** | Starts with a full game scan. After you adjust the scope, your choices stay in place. | Tailor the scan to your own inputs. |

Presets keep manually added folders and your GitHub preference. **Remove** only removes an entry from the scan. A baseline contains game data, so add the mods you want to check each time.

### What the switches do

- **Assets and configuration only (faster)** still fingerprints the build and reads the pack, including settings, models, scripts and references. It skips code analysis, address recovery and watch lists. You can reuse a data-only snapshot explicitly for asset comparisons. Automatic baseline selection skips it.
- **Check GitHub for mod loader updates** asks GitHub for public release information during **Review builds**. The installed `version.dll` is checked locally even when this is off. An unknown version means the analyzer could not read a version marker. No files are uploaded or installed. Matching labels alone cannot establish compatibility. If GitHub is unavailable, the local scan can still run.
- **Open HTML report when done** opens the saved report in your browser. Leave it off to stay in the desktop app.
- **Save reports in** changes where new scans go and where automatic comparison looks for older scans. Use **Reset to folder beside the app** to return to the default.

Comparing staging4 game folders 27601761 and 27634278 on one test PC took **47 seconds and 0.8 GiB peak memory** for assets, or **117 seconds and 1.7 GiB** for a full scan. These measurements cover the scanner process. Hardware, mods, game versions and saved snapshots affect actual use.

### Before you run

**Review builds** shows the selected game, previous build, available Steam branches, paths, abbreviated fingerprints and loader information. Check the source carefully if you switch branches. **Edit settings** returns without creating a report. **Run scan** starts the comparison or inventory. **Cancel** stops the current task and leaves earlier reports in place.

**Advanced inputs** accepts a numeric Steam build ID for an unidentified current copy, a JSON watch list for an explicit previous executable, and optional Ctrl+F8 ZIPs, logs or crash dumps from a test session. Leave these blank for an ordinary scan.

On **Reports**, try **Changes** with `air_lean_back_dps2` to see a changed setting and any recorded override. **Config** shows the current value. **References** follows names and IDs, and **Routine RVA** looks up an executable address relative to the image base. Use **Folder** for the raw files or **Open report** for the interactive HTML view.

## Check a mod

In **New scan**, choose **Previous game or saved scan** and browse to the last build your mod worked on. Drop the extracted mod folder containing its manifest or `override` directory into **Mods to check**, then choose **Review builds** and **Run scan**. Check **Overrides** and **Impact** in the report. Add other installed mods on a second pass to look for conflicts.

For optional automation, open PowerShell in the extracted analyzer folder and use the companion command-line executable. Replace the three example paths below.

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

On the **Reports** tab, select **Changes** and search for `air_lean_back_dps2` to see both the game change and the mod override. Choose **Config** to see the current value. The equivalent commands use `$a` and `$report` from the PowerShell example above.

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

In the desktop app, select **Previous game or saved scan**, leave **Assets and configuration only (faster)** unchecked and choose your watch list in **Advanced inputs**. Use a previous game folder or a full scan from version 1.1 or later with a matching executable hash. Bundled hashes and data-only scans lack the instruction detail needed here. To inspect a proposed target, select **Routine RVA** on the **Reports** tab and enter the new RVA, or run `& $a routine --index $tracked 0x123456` with the new RVA in place of the example number.

Verify what the surrounding code reads, who owns the field, and whether its type or units changed. For example, a setting that once lived directly in a structure may now live behind a pointer. Check `possible_owner` and `owner_operand` before reusing an offset. Leave dependent features disabled until you verify the addresses. If the compiler folded a function into its caller, avoid treating the caller as a replacement entry point.

</details>

## Troubleshooting and automation

- **Missing changes?** Check the comparison mode and baseline. Use `& $a timeline` to list scans in the default reports folder. Use `--inventory` when you want a snapshot without a comparison.
- **Slow scan?** Full comparisons can take several minutes and more than 1 GB of memory. Let Steam finish updating first. Use `--out` to put reports in a writable folder outside your game, mods, saves and baseline.
- **Checking a loader.** The analyzer fingerprints the installed `version.dll` when present. Scans work offline by default. The optional `--check-loader` flag requests public release metadata for [Dirt Town Mod Loader](https://github.com/veilednet/DirtTownModLoader/releases) from GitHub. It does not upload your files. A version match does not establish that a plugin works with the new game build.
- **Matching a session.** Add `--capture` for a Ctrl+F8 mark ZIP, `--log` for a text log or `--dump` for an existing Windows minidump. These are optional. Detailed dump support depends on the game build.
- **Using scripts or assistants.** Start with `status --index REPORT` and check `coverage` and `warnings`. The `complete` flag describes the full inventory only. Use `brief` for small slices of `changes.json`, passing each returned `next_offset` to `--offset` until it is `null`. Use `search` for definitions and references in `index.json`. Run `& $a update --help` for all scan options.

## Before you release your mod

- [ ] Confirm the target branch, executable and pack fingerprints against the build you intend to support.
- [ ] Review changed defaults, deliberate overrides and any unresolved dependencies.
- [ ] Test the packaged mod on a disposable site with a separate profile. Reproduce the affected action, then save, reload and repeat it.
- [ ] Test alongside the other mods you support. Record the game build, loader version if applicable, and what you actually tested.

**Keep reports private.** Snapshots, logs, dumps, watch lists and HTML reports can contain local paths, account IDs, game data and mod source. Share only a redacted excerpt needed to explain a problem. Keep raw reports, game files and saves out of public repositories.
