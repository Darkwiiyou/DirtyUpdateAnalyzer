using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using Json = System.Collections.Generic.Dictionary<string,object>;

public sealed partial class Desktop {
    bool reviewing, help, applyingPreset;

    bool FirstRun() {
        try {
            return !Directory.Exists(defaultOutput) || !Directory.EnumerateDirectories(defaultOutput,"scan-*")
                .Any(p=>File.Exists(Path.Combine(p,"summary.json")));
        } catch (IOException) { return true; }
          catch (UnauthorizedAccessException) { return true; }
    }

    void Tip(string name,string text) {
        var control=Get<FrameworkElement>(name);
        control.ToolTip=text;
        ToolTipService.SetShowOnDisabled(control,true);
        ToolTipService.SetShowDuration(control,20000);
        System.Windows.Automation.AutomationProperties.SetHelpText(control,text);
    }
    void StartLabel() {
        Btn("Start").Content=reviewing?"Run scan":busy?"Cancel":history||help?"New scan":"Review builds";
        Tip("Start",reviewing?"Analyze the displayed builds and write a new report.":busy?
            "Stop this task. Earlier reports are preserved.":history||help?"Return to scan settings.":
            "Check the selected game, baseline and loader before starting. No report is written yet.");
    }
    void ConfigureGuide() {
        Tip("NewScan","Choose game builds, mods and scan options.");
        Tip("Reports","Open saved reports, search results or select a baseline.");
        Tip("Help","Open the first-run guide, workflows and search examples.");
        Tip("Prepare","Choose Inventory only, enable executable analysis and clear any watch list. You can review settings first.");
        Tip("Compare","Use automatic comparison. You can still choose a specific previous build.");
        Tip("Game","Leave blank to find Dirt Town through Steam. You can also drop a game folder or dirttown.exe.");
        Tip("PickGame","Choose the current installation or an extracted backup game.");
        Tip("Mode","Automatic uses the newest different complete scan here, then bundled hashes. Choose an explicit build for repeatable results or Inventory only to save this build.");
        Tip("Baseline","The game your mod last worked with. Drop its folder, a saved scan folder or snapshot.json.gz.");
        Tip("PickBase","Choose a previous game installation or an entire scan folder.");
        Tip("PickSnapshot","Choose snapshot.json.gz from a saved report.");
        Tip("Installed","Include each folder directly under the current game's mods directory. Useful for checking conflicts.");
        Tip("Mods","Drop extracted mod folders to inspect overrides, references and conflicts. Leave empty to scan just the game when installed mods are off.");
        Tip("AddMod","Select an extracted mod folder with its manifest or override directory.");
        Tip("RemoveMod","Remove this selection from the scan. Files stay on disk.");
        Tip("Preset","Choose a starting scope. Your added mod folders and GitHub preference stay as selected.");
        Tip("Assets","Read game data, models, scripts, configuration and mod references. Skip code, address recovery and watch lists. These scans are excluded from automatic baselines.");
        Tip("Loader","Ask GitHub for DirtTownModLoader release metadata during review. No files are uploaded or installed. The local version.dll is checked even when offline.");
        Tip("AutoOpen","Open the offline HTML report in your default browser. It is saved either way.");
        Tip("Output","Each scan creates a separate folder here. Automatic comparison looks for earlier full scans in this location.");
        Tip("PickOutput","Choose a writable folder outside game, mod, save and baseline folders.");
        Tip("DefaultOutput","Use the Reports folder beside the executables.");
        Tip("Extra","Optional files for tracking native addresses and investigating a gameplay session.");
        Tip("Watch","A JSON file with a previous executable SHA-256 and named relative addresses. Requires an explicit full baseline and code analysis.");
        Tip("PickWatch","Select a JSON watch list for the previous game build.");
        Tip("BuildID","Enter a numeric Steam build ID only for an unrecognized current game copy. Leave blank for automatic identification.");
        Tip("Evidence","Drop Ctrl+F8 ZIP exports, text logs or Windows crash dumps from the test session. Reports may include private information.");
        Tip("AddEvidence","Select one or more session files. Use captures and logs from the same run.");
        Tip("RemoveEvidence","Exclude this file from the scan without deleting it.");
        Tip("ShowOutput","Open the current reports directory in File Explorer.");
        Tip("Edit","Return to settings without writing a report.");
        Tip("Legacy","Switch between this reports folder and the 1.1 reports in Local AppData.");
        Tip("Refresh","Read the list of saved scans again.");
        Tip("Scans","Select a previous run to open, search or reuse.");
        Tip("OpenReport","Open this scan's local report.html in your default browser.");
        Tip("OpenFolder","Open the selected scan folder, including its JSON files and snapshot.");
        Tip("Reuse","Compare the current game with this scan's saved snapshot.");
        Tip("Kind","Changes searches differences. References follows IDs. Config searches current values. Routine RVA inspects code by relative address.");
        Tip("Query","Enter a name, path, value or address such as 0x123456. Use an empty Changes search to list all differences.");
        Tip("Find","Search the saved scan without reading the game again.");
        Tip("Back","Show the previous page of matches.");
        Tip("Next","Show the next page of matches.");
        Choice("Preset").SelectionChanged+=delegate { ApplyPreset(); };
        Choice("Mode").SelectionChanged+=delegate { Customize(); };
        foreach (string name in new[]{"Assets","Installed"}) {
            var check=Get<CheckBox>(name);
            check.Checked+=delegate { Customize(); };
            check.Unchecked+=delegate { Customize(); };
        }
        UpdateHints();
    }

    void ApplyPreset() {
        int preset=Choice("Preset").SelectedIndex;
        applyingPreset=true;
        try {
            if (preset!=0) {
                Get<CheckBox>("Installed").IsChecked=preset==3;
                Get<CheckBox>("Assets").IsChecked=preset==1;
                if (preset==2) Choice("Mode").SelectedIndex=1;
                else if (Choice("Mode").SelectedIndex==1 && Input("Baseline")=="") Choice("Mode").SelectedIndex=0;
            }
        } finally { applyingPreset=false; }
        UpdateHints();
    }
    void Customize() {
        if (applyingPreset) return;
        Choice("Preset").SelectedIndex=0;
        UpdateHints();
    }
    void UpdateHints() {
        Text("PresetHint",new[]{
            "Choose your own scope or start with a preset.",
            "Check data and selected mods. Skip code and watch lists.",
            "Choose a previous game or full scan for code comparisons.",
            "Full scan plus installed mods. Check conflicts and duplicate IDs."
        }[Choice("Preset").SelectedIndex]);
        Text("Estimate",Checked("Assets")?
            "Data only. About 47 sec and 0.8 GiB RAM in a staging test. Automatic baselines skip this scan.":
            "Full scan with code. About 2 min and 1.7 GiB RAM in a staging test. Actual usage varies.");
    }

    static string Value(Json data,string key) {
        object value;
        return data!=null && data.TryGetValue(key,out value)?Convert.ToString(value):"";
    }
    void Describe(string slot,Json id,string path) {
        if (id==null) {
            Text(slot,"Inventory only");
            Text(slot+"Path",path);
            Text(slot+"Hash","");
            return;
        }
        string build=Value(id,"build");
        string branch=id.ContainsKey("steam")?Value(id["steam"] as Json,"branch"):"";
        Text(slot,(build==""?"Unknown build":build)+(branch!=""?"   ·   "+branch:"")+
            (Value(id,"build_source")=="manual"?" (manual)":""));
        Text(slot+"Path",path);
        string hashes=String.Join("   ",new[]{"sha256","pack_sha256"}.Select(k=>{
            string hash=Value(id,k);
            return (k=="sha256"?"EXE ":"Pack ")+(hash==""?"unknown":hash.Substring(0,Math.Min(hash.Length,12)));
        }));
        Text(slot+"Hash",hashes);
    }
    void PresentReview(Json data) {
        var target=(Json)data["target"];
        var baseline=data["baseline"] as Json;
        string mode=Value(data,"comparison");
        string source=Value(data,"source");
        bool bundled=mode=="bundled hashes";
        if (bundled) source="Bundled fingerprints";
        else if (baseline==null) source=Choice("Mode").SelectedIndex==2?"Inventory only selected.":"No eligible saved scan or bundled reference.";
        Describe("Previous",baseline,source);
        Describe("Current",target,Value(data,"game"));
        Text("Scope",(Checked("Assets")?"Assets and configuration":"Full scan")+"   ·   "+data["mods"]+
            (Convert.ToInt32(data["mods"])==1?" mod folder":" mod folders"));
        string message=baseline==null?"This scan will save an inventory without calculating changes.":
            bundled?"Bundled hashes can flag differences. Use a previous game or full scan for old values and code recovery.":
            mode=="explicit"?"Using your selected baseline.":"Using the latest different complete scan in this reports folder.";
        if (baseline!=null) {
            if (Value(target,"sha256")==Value(baseline,"sha256") && Value(target,"pack_sha256")==Value(baseline,"pack_sha256"))
                message+=" Both builds have identical file fingerprints.";
            else message+=" Check that these builds belong to the intended branches.";
            if ((bool)data["partial"]) message+=" The saved baseline has no executable data.";
        }
        Text("Comparison",message);
        var loader=(Json)data["loader"];
        string installed=Value(loader,"version"),latest=Value(loader,"latest");
        Text("InstalledVersion",!(bool)loader["installed"]?"No version.dll found":installed==""?"Version unknown":installed);
        Text("LatestVersion",latest!=""?latest:Checked("Loader")?"Lookup unavailable":"Offline · check disabled");
        string details=latest!=""?"A release tag alone cannot confirm compatibility. No updates are installed.":
            "Use Edit settings to change the optional GitHub check. The scan can run offline.";
        if (latest!="" && installed!="")
            details=(latest.TrimStart('v','V')==installed?"Version labels match. ":"Version labels differ. ")+details;
        var warnings=((System.Collections.IEnumerable)data["warnings"]).Cast<string>();
        Text("LoaderInfo",String.Join("\n",warnings.Concat(new[]{details})));
        Text("ReviewHint",Get<TextBlock>("Estimate").Text+"  •  "+(Checked("AutoOpen")?"HTML report opens automatically.":"Open the saved report from Reports."));
        timer.Stop();
        reviewing=true;
        Show("Progress",false);
        Show("Form",false);
        Show("Review",true);
        Show("Edit",true);
        Get<ScrollViewer>("Review").ScrollToTop();
        StartLabel();
        Status("Check the builds, then run the scan.");
    }
    void SendDecision(bool run) {
        worker.StandardInput.WriteLine(run?"run":"cancel");
        worker.StandardInput.Flush();
        reviewing=false;
        Show("Edit",false);
        Show("Progress",true);
        StartLabel();
        Btn("Start").IsEnabled=run;
        phase=run?"Starting scan":"Returning to settings";
        Status(phase);
        elapsed.Restart();
        timer.Start();
    }
}
