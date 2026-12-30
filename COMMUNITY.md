# DirtyUpdateAnalyzer 1.4.1

For the game-free practice scan, bounded JSON pages, project manifests, loader checks and resumable tasks, see [the guided workflow](WORKFLOW.md). Run `DirtTownUpdateAnalyzer.exe practice --out Trial` to begin. Local builds are unsigned unless explicitly signed.

**Intended for Dirt Town mod updates only.** Compare builds, check your mods and decide what to retest. The Windows x64 app reads local files and leaves the game, saves and mods untouched. It runs without PowerShell, Python, a mod loader or administrator access.

## Explore the last two staging4 updates

Open either HTML file in **ExampleReports** from the extracted package. The separate `-reports.zip` contains both offline reports. You can read and search them without launching the analyzer or installing the game.

| Update | Changed assets | Configuration differences |
|---|---:|---:|
| [27535554 → 27601761](ExampleReports/staging4-27535554-to-27601761.html) | 31 | 56 |
| [27601761 → 27634278](ExampleReports/staging4-27601761-to-27634278.html) | 31 | 18 |

Try **Fields** and search for `air_lean_back_dps2` in both reports. The first update adds the setting at **627**. The second changes it to **690**. A mod carrying forward 627 can hide the newer default. Search **Impact** for `dirtbike` to trace related assets.

These are historical comparisons for reading. They omit local paths, session evidence, private watch lists, raw game text and executable contents. They stay outside your scan history and cannot be selected as baselines. For your next patch, keep your own complete scan folder.

## First scan

1. Extract the entire Windows ZIP to a writable folder outside the game and mods. Keep both executables together.
2. Double-click **DirtyUpdateAnalyzer.exe**. If Steam has yet to update your game, choose **Save a pre-update baseline** to prepare a full inventory. Otherwise choose **Game already updated**. Leave **Current game** blank for Steam discovery or browse to your installation.
3. Leave **Automatic baseline** selected for a first look. For a repeatable comparison, choose **Previous game or saved scan** and select the old game folder, a scan folder or its `snapshot.json.gz`. Choose **Inventory only** to record a build without comparing it.
4. Add extracted mod folders under **Mods to check** or include installed mods. Leave **Assets and configuration only (faster)** unchecked for a full snapshot.
5. Choose **Review builds**, verify the inputs and click **Run scan**. When the HTML report opens, check the warnings in **Build details**, then inspect **Assets**, **Fields** or **Inventory**.

Each run saves a new `Reports\scan-…` folder beside the executables. Use **Reports folder** to find it or **Change** to choose another writable location outside all inputs. Keep your pre-patch scan. Automatic comparison uses the most recent complete scan in the selected reports folder with a different EXE or pack hash. Check the branch before relying on it.

Open **Reports** to search changes, references, config values or a target routine RVA. Select **Use as baseline** to compare against a saved scan. **Earlier reports** reads version 1.1 scans from `%LOCALAPPDATA%\DirtTownUpdateAnalyzer\Reports` in place. If you move the app, keep the Reports folder with it.

For a first comparison this distribution includes hash references for staging4 builds 27601761 and 27634278 and staging5 builds 27678834 and 27700264. The closest lower numbered reference is selected when available. Automatic selection can cross branches. Use `--same-branch` on the command line to require a known branch match. Hash references identify changed assets, gameplay field paths by position, new values, shader changes and unique function hashes. They omit previous values, translation text, mesh detail, script diffs and instruction context. An unknown build without Steam metadata needs --build-id or an explicit baseline. With no reference you still get an inventory.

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

## Optional command line

For automation, use the companion **DirtTownUpdateAnalyzer.exe**. These PowerShell examples run from the extracted folder. Replace the paths with your own. Repeat --mod for each mod folder, or use --installed-mods to include the folders directly under the game's mods directory.

~~~powershell
$a = '.\DirtTownUpdateAnalyzer.exe'
$r = (& $a update --game 'D:\Dirt Town' --baseline 'D:\Previous game' --mod 'D:\My mod' --open | Select-Object -Last 1)
if ($LASTEXITCODE) { throw 'Scan failed' }
& $a brief --index $r --kind fields --limit 5
& $a brief --index $r --query dirtbike
& $a search --index $r excavator
& $a config --index $r air_lean
& $a timeline
~~~

The last output line of a successful update is its report directory. A saved scan directory or snapshot.json.gz can replace the previous game. Use --inventory to skip comparison, --assets-only for a lighter scan, --out to select the reports root and --help for options. Keep the reports root outside input folders. Full analysis can take several minutes and use over a gigabyte of memory. The scanner does not change game or mod files.

**Overrides** compares previous, current and mod TOML values with a full baseline. A previous default can hide a game change. A divergent edit can be intentional. **Impact** follows incoming links from changed files through models, vehicles, materials, recipes and other declarations. **Source** lists literal matches in mod code and data. **References** and **Providers** cover the selected inputs. Duplicate IDs and competing overrides need manual load-order review. Dynamic scripts, generated assets and native behavior cannot be inferred reliably from file names. Check missing links against runtime registrations.

## Investigate a change

- A full comparison separates gameplay fields from translations. Named arrays use unique id or name keys where possible. Translation rows use English source text and occurrence, so changed English copy appears as removal and addition. Other arrays use position. Added or removed files appear in Assets. Script changes use a unified line diff. DIGM v2, v3 and v4 report header counts and node records. Other resources receive decoded hashes and sizes.
- The executable view covers x64 unwind ranges, PE sections, imports, named exports and printable ASCII or UTF-16LE strings. Function ranges can be fragments. Leaf routines without unwind records are absent. Code matches use unique byte hashes, then unique opcode sequences, then ranked leads based on uncommon instruction windows and referenced strings. Paired callers can add support to a lead with shared instruction windows. An unresolved or unpaired range does not establish deletion or addition. Similar code may have different behavior.
- For a target address run the routine command with a relative virtual address, for example `routine --index <report> 0x123456`. It shows containing range, direct calls and tail jumps, incoming references, string references and selected displacements (including separately labeled stack and base-pointer accesses) and immediate operands. Operands compares values in locally unique seven-instruction contexts, using adjacent contexts to distinguish repeated access patterns. Patterns groups repeated shifts. The context, type, owner, array representation and stride need independent confirmation. Scores are relative weights. No addresses or edits are applied.
- Repeat --capture with Ctrl+F8 mark ZIPs, --log with text logs and --dump with optional existing Windows minidumps. Review excluded captures, tick and run matches, warnings and process evidence before drawing conclusions. Revision matches alone cannot tie logs to a session. Detailed dump scene recovery is limited to known layouts. Reports are observations, never a gameplay pass.
- The installed version.dll is fingerprinted when present. --check-loader optionally requests public release metadata from the veilednet/DirtTownModLoader GitHub API. A mention in release notes or an embedded version string alone cannot confirm compatibility. No files are uploaded. All other analysis is offline.

## Track addresses across a patch

Use two full game folders or a previous 1.1 scan plus the updated game. Full snapshots now retain instruction lengths, opcode order, nearby labels and possible pointer accesses. Older snapshots still work for basic comparisons. Re-scan the previous game for the additional evidence. Bundled hashes alone cannot recover instruction positions.

To track your own sites, save a local watch.json with the previous executable SHA-256 from summary.json and named old relative virtual addresses. The examples below are placeholders. Replace them with your own hash and addresses. Use the beginning of a routine, an instruction boundary inside it, or the first byte of an encoded displacement or immediate. No absolute process addresses or target guesses are required.

~~~json
{
  "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "addresses": {
    "my reader": "0x123456",
    "my field": "0x123459"
  }
}
~~~

~~~powershell
$a = '.\DirtTownUpdateAnalyzer.exe'
$r = (& $a update --baseline 'D:\Previous game' --game 'D:\Dirt Town' --watch .\watch.json --open | Select-Object -Last 1)
if ($LASTEXITCODE) { throw 'Scan failed' }
& $a brief --index $r --kind watch
~~~

Watch results appear first in the report. A mismatched baseline hash stops the comparison. Generic function and operand recovery runs without a watch list too.

- Check each target against the old instruction and its callers. New matching methods compare uncommon callees, ordered opcode windows, gaps in both directions, nearby labels, indexed addressing and field pairs. Exact byte identity, similar code, a possible shared body and an interior instruction are different observations. Possible inlining lists candidate containers without assigning a callable entry.
- Check possible_owner and owner_operand before interpreting a new value as a direct field. An owner lead with member zero suggests a pointer followed by a zero-offset access. This is a short register trace. Branches, aliasing, implicit register writes or compiler changes can invalidate it. Stack and base-pointer references may be temporary values.
- Value-only hints require multiple functions supporting the same change and substantial disappearance of the old displacement. They do not establish an object type or select an address. Other operands in a function with the same numeric value are review sites only. Leave unresolved sites unmodified until corroborated.
- Keep watch files private if they identify your mod internals. Large builds can produce large reports. Use brief to read small sections.

## For scripts and assistants

Start with `status --index REPORT`. Check `coverage` for comparison scope and requested inputs. Use `next` to review a task or `brief` with `--kind` or `--query` to inspect one section. Use --offset with the returned next_offset until null. Search returns definitions and both directions of links. Index.json stores the graph. Evidence.json stores optional observations. Snapshot.json.gz is the reusable game inventory. Each scan gets a new directory. Failed inputs are listed in warnings. A successful process exit means the report was produced. Check comparison, counts and warnings before treating an empty section as unchanged.

**Keep reports local.** They can contain source paths, machine names, account IDs, log excerpts, game strings, configuration values, script text and session information. Distribute the analyzer ZIP separately. Never share raw dumps, saves, snapshots or an unreviewed report.

## Verify a GitHub Actions build

Download the Windows ZIP from the [1.4.1 release](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/releases/tag/v1.4.1). GitHub displays a SHA-256 digest for each download. The immutable release locks the tag and assets at publication. The build attestation covers all three ZIPs and both Windows executables. If you download the **DirtyUpdateAnalyzer** artifact from the [tag's workflow run](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/actions/workflows/build.yml), extract the outer download before verifying the individual files.

With [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify) installed and authenticated, run this command from the folder containing the Windows ZIP.

~~~powershell
gh attestation verify .\DirtTownUpdateAnalyzer-1.4.1-win64.zip --repo Darkwiiyou/DirtyUpdateAnalyzer --signer-workflow Darkwiiyou/DirtyUpdateAnalyzer/.github/workflows/build.yml --source-ref refs/tags/v1.4.1 --deny-self-hosted-runners
~~~

To check an extracted executable, replace the ZIP path with its path. Add `--source-digest` followed by the full commit SHA from the run to require that exact source revision. For a development build from main, change the source ref to `refs/heads/main`. Verification ties the file to its GitHub build. Windows Authenticode signing remains separate.

## Build from the source ZIP

The source ZIP includes the two reviewed HTML examples. To replace them for a future release, run `python make_examples.py <older-scan-folder> <newer-scan-folder>` with consecutive full, explicit game-only comparisons. Review the generated HTML for private data, update the two filenames in `EXAMPLES` in `build_community.py` and revise the examples above. Keep the original scan directories outside the package.

On 64-bit Windows use .NET Framework 4.8 with its C# compiler and WPF assemblies, Python 3.12, iced-x86 1.22.0 and PyInstaller 6.22.3. From the extracted source directory run these commands.

~~~powershell
python -m pip install --only-binary=:all: --require-hashes -r requirements-build.txt -r requirements-test.txt
python -m unittest discover -s tests
python build_community.py
python -B tests/check_packages.py
~~~

The package check verifies ZIP contents and archive integrity, reruns the source tests, checks the scanner version and renders the desktop app off screen. No game installation is required. The optional gameplay data comparison in `tests/DesktopTest.cs` takes three paths when you compile that test separately. Supply a current game folder, a previous game folder and a mod that carries the old dirtbike `air_lean_back_dps2` default across builds 27601761 and 27634278.

Builds are unsigned by default. To sign both executables before packaging, use the Windows SDK [SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool) and a code-signing certificate in the current user's Personal store. Set `$thumbprint` and `$timestampUrl` to your certificate thumbprint and RFC 3161 service URL. Add `--signtool` with the full tool path if needed.

~~~powershell
python build_community.py --sign $thumbprint --timestamp $timestampUrl
~~~

The build checks both signatures and timestamps before writing new ZIPs. If signing fails, any old ZIPs in the output folder belong to a previous build.

To make new optional hash references, first produce full local scans, then run the command below before rebuilding. Only use clean game scans. The compact file holds fingerprints and paths, without raw game payloads.

~~~powershell
$env:PYTHONPATH='tools'
python tools/inspector/reference_data.py build/compact.json.gz <previous-snapshot.json.gz> <current-snapshot.json.gz>
~~~

Windows, source and reports packages appear under `build/community`.

## License

DirtyUpdateAnalyzer’s original code and documentation are available under the [MIT License](https://github.com/Darkwiiyou/DirtyUpdateAnalyzer/blob/main/LICENSE). Keep the copyright and permission notices with copies or substantial portions of the software. The stated mod-update purpose describes the intended workflow. The license permits other uses.

The DIGP reader retains MasterKnack’s separate MIT notice. See [third-party notices](THIRD_PARTY_NOTICES.txt) for the decoder, Python and bundled runtime components. The analyzer license grants no rights to third-party game or mod content.
