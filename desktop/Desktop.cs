// Windows desktop front end. All game inspection stays in the portable scanner.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;
using Json = System.Collections.Generic.Dictionary<string,object>;
using Dialog = System.Windows.Forms.FolderBrowserDialog;

public sealed partial class Desktop {
    public readonly Window Window;
    readonly string home = AppDomain.CurrentDomain.BaseDirectory;
    readonly string earlier = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                            "DirtTownUpdateAnalyzer", "Reports");
    readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 16000000 };
    readonly DispatcherTimer timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
    readonly Stopwatch elapsed = new Stopwatch();
    Process worker;
    string phase, selected, defaultOutput;
    int page, next;
    bool busy, history, legacy;

    [STAThread]
    public static void Main(string[] args) {
        try {
            var app = new Application();
            app.Run(new Desktop(args).Window);
        } catch (Exception e) {
            MessageBox.Show(e.GetBaseException().Message, "DirtyUpdateAnalyzer");
        }
    }

    T Get<T>(string name) where T:class { return (T)Window.FindName(name); }
    Button Btn(string n) { return Get<Button>(n); }
    TextBox Box(string n) { return Get<TextBox>(n); }
    ListBox List(string n) { return Get<ListBox>(n); }
    ComboBox Choice(string n) { return Get<ComboBox>(n); }
    bool Checked(string n) { return Get<CheckBox>(n).IsChecked == true; }
    void Text(string n, string value) { Get<TextBlock>(n).Text = value; }
    void Show(string n, bool on) { Get<UIElement>(n).Visibility = on ? Visibility.Visible : Visibility.Collapsed; }
    string Input(string n) { return Box(n).Text.Trim().Trim('"'); }
    void Status(string text) {
        Text("Status",text);
        Get<TextBlock>("Status").ToolTip = text;
    }
    void Error(Exception e) {
        if (!Window.IsVisible) { Status("Error: "+e.GetBaseException().Message); return; }
        Status("Check the selected files and folders.");
        MessageBox.Show(Window,e.GetBaseException().Message,"DirtyUpdateAnalyzer",MessageBoxButton.OK,MessageBoxImage.Warning);
    }
    void Click(string name, Action action) {
        Btn(name).Click += delegate { try { action(); } catch (Exception e) { Error(e); } };
    }

    public Desktop(string[] args) {
        var assembly = Assembly.GetExecutingAssembly();
        using (var xaml = assembly.GetManifestResourceStream("Main.xaml"))
            Window = (Window)XamlReader.Load(xaml);
        Window.Height=Math.Min(Window.Height,SystemParameters.WorkArea.Height);
        Window.Width=Math.Min(Window.Width,SystemParameters.WorkArea.Width);
        Text("Version","Dirt Town mod updates only   /   v" + assembly.GetName().Version.ToString(3));
        defaultOutput = Path.Combine(home,"Reports");
        Box("Output").Text = defaultOutput;
        Box("Output").TextChanged += delegate { UpdatePath(); };
        Box("Game").TextChanged += delegate { GameHint(); };
        Box("Game").IsKeyboardFocusWithinChanged += delegate { GameHint(); };
        Choice("Mode").SelectionChanged += delegate { UpdateMode(); };
        Get<Expander>("Extra").Expanded += delegate {
            Window.Dispatcher.BeginInvoke(new Action(()=> Get<ScrollViewer>("Form").ScrollToEnd()),DispatcherPriority.Loaded);
        };
        Click("PickGame",()=>Folder(p=>Box("Game").Text=p));
        Click("PickBase",()=>Folder(p=>Box("Baseline").Text=p));
        Click("PickSnapshot",()=>Files("Scan snapshot|snapshot.json.gz;*.json.gz",false,p=>Box("Baseline").Text=p));
        Click("PickOutput",()=>Folder(p=>Box("Output").Text=p));
        Click("DefaultOutput",()=>Box("Output").Text=defaultOutput);
        Click("PickWatch",()=>Files("Watch list|*.json",false,p=>Box("Watch").Text=p));
        Click("AddMod",()=>Folder(p=>Add("Mods",p)));
        Click("AddEvidence",()=>Files("Evidence|*.log;*.txt;*.zip;*.dmp;*.mdmp|All files|*.*",true,p=>Add("Evidence",p)));
        foreach (string name in new[]{"Game","Baseline","Watch","Mods","Evidence"}) {
            var control = Get<UIElement>(name);
            control.PreviewDragOver += (s,e)=> {
                e.Effects = e.Data.GetDataPresent(DataFormats.FileDrop) ? DragDropEffects.Copy : DragDropEffects.None;
                e.Handled = true;
            };
            control.PreviewDrop += (s,e)=> {
                e.Handled = true;
                var paths = e.Data.GetData(DataFormats.FileDrop) as string[];
                if (paths == null || paths.Length == 0) return;
                if (control is TextBox) Box(name).Text = paths[0];
                else foreach (var p in paths) Add(name,p);
            };
        }
        foreach (var pair in new[]{Tuple.Create("Mods","RemoveMod"),Tuple.Create("Evidence","RemoveEvidence")}) {
            var list = List(pair.Item1);
            var remove = Btn(pair.Item2);
            remove.IsEnabled = false;
            list.SelectionChanged += delegate { remove.IsEnabled = list.SelectedIndex>=0; };
            Click(pair.Item2,()=>list.Items.Remove(list.SelectedItem));
        }
        Click("NewScan",()=>Switch(false));
        Click("Help",()=>Switch(false,null,true));
        Click("Prepare",()=> {
            Choice("Preset").SelectedIndex=0;
            Choice("Mode").SelectedIndex=2;
            Get<CheckBox>("Assets").IsChecked=false;
            Box("Watch").Clear();
            Switch(false);
        });
        Click("Compare",()=> { Choice("Mode").SelectedIndex=0; Switch(false); });
        Click("Edit",()=>SendDecision(false));
        Click("Reports",()=>Switch(true));
        Click("Refresh",()=>LoadReports(null));
        Click("Legacy",()=> { legacy=!legacy; LoadReports(null); });
        Click("ShowOutput",()=> {
            string path=ReportsPath();
            if (!Directory.Exists(path)) throw new IOException("No reports folder yet. Run a scan or choose an existing folder.");
            Open(path);
        });
        Click("OpenReport",()=>Open(Path.Combine(selected,"report.html")));
        Click("OpenFolder",()=>Open(selected));
        Click("Reuse",()=> {
            Box("Baseline").Text=selected;
            Choice("Mode").SelectedIndex=1;
            Switch(false);
        });
        List("Scans").SelectionChanged += delegate { SelectReport(); };
        Click("Find",()=>Query(0));
        Click("Next",()=>Query(next));
        Click("Back",()=>Query(Math.Max(0,page-8)));
        Box("Query").TextChanged += delegate { Show("Paging",false); };
        Choice("Kind").SelectionChanged += delegate { Show("Paging",false); };
        Box("Query").KeyDown += (s,e)=> { if (e.Key==System.Windows.Input.Key.Enter && !busy) Query(0); };
        Click("Start",()=> {
            if (reviewing) SendDecision(true);
            else if (busy) {
                if (worker!=null && !worker.HasExited) {
                    worker.StandardInput.WriteLine("cancel");
                    worker.StandardInput.Flush();
                    phase="Cancelling";
                    Btn("Start").IsEnabled=false;
                }
            } else if (history || help) Switch(false);
            else Scan();
        });
        Window.Closing += (s,e)=> {
            if (reviewing) { worker.StandardInput.Close(); return; }
            if (busy) { e.Cancel=true; Status("Cancel the running task before closing."); }
        };
        timer.Tick += delegate { Status(phase+"   ·   "+elapsed.Elapsed.ToString(@"mm\:ss")); };
        ConfigureGuide();
        if (args.Length>0) Box("Game").Text=args[0];
        if (args.Length>1 && args[1]!="") { Box("Baseline").Text=args[1]; Choice("Mode").SelectedIndex=1; }
        UpdateMode();
        Switch(false,null,args.All(String.IsNullOrWhiteSpace) && FirstRun());
    }

    void GameHint() { Show("GameHint",!Box("Game").IsKeyboardFocused && Input("Game")==""); }
    void UpdateMode() {
        int i=Choice("Mode").SelectedIndex;
        Show("BaseRow",i==1);
        Text("ModeHint",new[]{
            "Uses the latest different full scan, then bundled hashes if available. Check the branch in the report.",
            "Choose a previous game, a saved scan folder or snapshot.json.gz.",
            "Save this build for a future comparison. No changes will be calculated."
        }[i]);
    }
    void Add(string name,string path) {
        var list=List(name);
        if (!list.Items.Cast<string>().Contains(path,StringComparer.OrdinalIgnoreCase)) list.Items.Add(path);
        list.SelectedItem=path;
        list.ScrollIntoView(path);
    }
    void Folder(Action<string> set) {
        using (var dialog=new Dialog()) {
            dialog.Description="Select a folder";
            if (dialog.ShowDialog()==System.Windows.Forms.DialogResult.OK) set(dialog.SelectedPath);
        }
    }
    void Files(string filter,bool many,Action<string> set) {
        var dialog=new Microsoft.Win32.OpenFileDialog { Filter=filter, Multiselect=many };
        if (dialog.ShowDialog(Window)==true) foreach (string p in dialog.FileNames) set(p);
    }
    static void Open(string path) {
        if (!Directory.Exists(path) && !File.Exists(path)) throw new IOException("Could not find "+path);
        Process.Start(new ProcessStartInfo(path) { UseShellExecute=true });
    }
    string ReportsPath() {
        if (history && legacy) return earlier;
        if (Input("Output")=="") return defaultOutput;
        try { return Path.Combine(home,Input("Output")); }
        catch (ArgumentException) { return Input("Output"); }
    }
    void UpdatePath() {
        Text("OutputPath",ReportsPath());
        Get<TextBlock>("OutputPath").ToolTip=ReportsPath();
    }
    void Switch(bool showHistory,string folder=null,bool showHelp=false) {
        help=showHelp;
        history=showHistory;
        legacy=false;
        Show("Guide",help);
        Show("Form",!history && !help);
        Show("History",history);
        foreach (var n in new[]{"NewScan","Reports","Help"}) {
            bool active=n==(help?"Help":history?"Reports":"NewScan");
            Btn(n).Background=active ? Brushes.White : Brushes.Transparent;
            Btn(n).Foreground=active ? Brushes.DarkSlateGray : Brushes.White;
        }
        StartLabel();
        UpdatePath();
        if (history) LoadReports(folder);
        else Status(help?"Choose a workflow or open New scan.":"Ready to review");
    }
    static string Label(Json info,string key) {
        var build=info[key] as Json;
        if (build==null) return "Inventory";
        return Convert.ToString(build["build"] ?? build["revision"] ?? "Unknown");
    }
    void LoadReports(string target) {
        UpdatePath();
        Btn("Legacy").Content=legacy ? "Current reports" : "Earlier reports";
        var list=List("Scans");
        list.Items.Clear();
        int index=0, skipped=0;
        string root=ReportsPath();
        if (Directory.Exists(root)) {
            foreach (var dir in Directory.GetDirectories(root,"scan-*").OrderByDescending(x=>x)) {
                try {
                    var file=Path.Combine(dir,"summary.json");
                    var info=json.Deserialize<Json>(File.ReadAllText(file));
                    string builds=(info["baseline"]==null?"":Label(info,"baseline")+" → ")+Label(info,"target");
                    string stamp=File.GetLastWriteTime(file).ToString("dd MMM yyyy   HH:mm:ss");
                    var item=new ListBoxItem { Tag=dir, ToolTip=dir, Padding=new Thickness(10,8,10,8),
                        Content=builds+Environment.NewLine+stamp };
                    if (dir==target) index=list.Items.Count;
                    list.Items.Add(item);
                } catch (Exception) { skipped++; }
            }
        }
        if (list.Items.Count>0) list.SelectedIndex=index;
        else SelectReport();
        Status((list.Items.Count==0 ? "No saved scans here." : list.Items.Count+" saved scans")+
            (skipped>0 ? "   ·   "+skipped+" incomplete or unreadable" : ""));
    }
    void SelectReport() {
        var item=List("Scans").SelectedItem as ListBoxItem;
        selected=item==null ? null : (string)item.Tag;
        Show("Paging",false);
        Show("Actions",false);
        Show("QueryBar",false);
        Text("Details","");
        Text("Heading","No report selected");
        Box("Results").Text="Start a new scan or choose another reports folder.";
        Box("Query").Clear();
        if (selected==null) return;
        try {
            var info=json.Deserialize<Json>(File.ReadAllText(Path.Combine(selected,"summary.json")));
            var counts=(Json)info["counts"];
            var warnings=((System.Collections.IEnumerable)info["warnings"]).Cast<string>().ToArray();
            Text("Heading","Build "+Label(info,"target"));
            Text("Details",info["comparison"]+"   ·   "+info["assets"]+" assets   ·   "+info["mods"]+
                (Convert.ToInt32(info["mods"])==1?" mod":" mods")+"   ·   "+warnings.Length+
                (warnings.Length==1?" warning":" warnings"));
            Btn("OpenReport").IsEnabled=File.Exists(Path.Combine(selected,"report.html"));
            Btn("Reuse").IsEnabled=File.Exists(Path.Combine(selected,"snapshot.json.gz"));
            Show("Actions",true);
            Show("QueryBar",true);
            var lines=new List<string>();
            if (warnings.Length>0) { lines.Add("Warnings"); lines.AddRange(warnings); lines.Add(""); }
            if (!(bool)info["complete"]) lines.Add("Partial or data-only scan. Automatic comparison requires a full scan.\n");
            if (info.ContainsKey("coverage")) {
                var coverage=(Json)info["coverage"];
                lines.Add("Comparison   "+coverage["comparison"]);
                lines.Add("Review tasks   "+((Json)info["sections"])["tasks"]);
                lines.Add("Gameplay verification   "+coverage["verification"]+"\n");
            }
            lines.AddRange(counts.Select(x=>x.Key+"    "+x.Value));
            lines.Add("\nOpen report for full details or search above.");
            Box("Results").Text=String.Join(Environment.NewLine,lines);
            Box("Results").ScrollToHome();
        } catch (Exception e) { Box("Results").Text=e.Message; }
    }
    List<string> ScanArgs() {
        var args=new List<string>{"update","--out",ReportsPath()};
        if (Input("Game")!="") args.AddRange(new[]{"--game",Input("Game")});
        int mode=Choice("Mode").SelectedIndex;
        if (mode==1) {
            if (Input("Baseline")=="") throw new ArgumentException("Choose a previous game or saved scan first.");
            args.AddRange(new[]{"--baseline",Input("Baseline")});
        }
        if (mode==2) args.Add("--inventory");
        if (Checked("Installed")) args.Add("--installed-mods");
        if (Checked("Assets")) args.Add("--assets-only");
        if (Checked("Loader")) args.Add("--check-loader");
        if (Input("BuildID")!="") args.AddRange(new[]{"--build-id",Input("BuildID")});
        if (Input("Watch")!="") {
            if (mode!=1 || Checked("Assets")) throw new ArgumentException("A watch list needs a previous game or full saved scan. Clear Assets and configuration only.");
            args.AddRange(new[]{"--watch",Input("Watch")});
        }
        foreach (string mod in List("Mods").Items) args.AddRange(new[]{"--mod",mod});
        foreach (string file in List("Evidence").Items) {
            var ext=Path.GetExtension(file).ToLowerInvariant();
            args.AddRange(new[]{ext==".zip" ? "--capture" : (ext==".dmp" || ext==".mdmp") ? "--dump" : "--log",file});
        }
        return args;
    }
    // Quote for the Windows C runtime, including a trailing slash on a drive root.
    static string Quote(string s) {
        var b=new StringBuilder("\"");
        int n=0;
        foreach (char c in s) {
            if (c=='\\') { n++; continue; }
            if (c=='"') b.Append('\\',n+1);
            b.Append('\\',n).Append(c);
            n=0;
        }
        return b.Append('\\',n*2).Append('"').ToString();
    }
    void SetBusy(bool value) {
        busy=value;
        foreach (string n in new[]{"Form","History","Reports","NewScan","Help"}) Get<UIElement>(n).IsEnabled=!value;
        if (!busy) {
            reviewing=false;
            Show("Review",false);
            Show("Edit",false);
            Show("Form",!history && !help);
        }
        Show("Progress",value);
        Btn("Start").IsEnabled=true;
        StartLabel();
        if (busy) { phase="Starting analyzer"; elapsed.Restart(); timer.Start(); Status(phase); }
        else { timer.Stop(); elapsed.Stop(); }
    }
    async Task<string> Execute(List<string> args) {
        var start=new ProcessStartInfo(Path.Combine(home,"DirtTownUpdateAnalyzer.exe"),String.Join(" ",args.Select(Quote))) {
            UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=home,
            RedirectStandardInput=true, RedirectStandardOutput=true, RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8, StandardErrorEncoding=Encoding.UTF8
        };
        start.EnvironmentVariables["DIRT_ANALYZER_DESKTOP"]="2";
        SetBusy(true);
        try {
            using (worker=Process.Start(start)) {
                var errors=worker.StandardError.ReadToEndAsync();
                string last="",line;
                while ((line=await worker.StandardOutput.ReadLineAsync())!=null) {
                    if (line.StartsWith("REVIEW ") && Btn("Start").IsEnabled) {
                        PresentReview(json.Deserialize<Json>(line.Substring(7)));
                        continue;
                    }
                    if (line.StartsWith("Indexing ")) phase=line.StartsWith("Indexing decoded")?"Reading game assets":"Analyzing executable";
                    else if (line.StartsWith("Comparing ") || line.StartsWith("Reading ") || line.StartsWith("Checking ") || line.StartsWith("Writing ")) phase=line;
                    if (line.Length>0) last=line;
                }
                await Task.Run(()=>worker.WaitForExit());
                string error=await errors;
                if (worker.ExitCode==130) {
                    Status(phase=="Returning to settings"?"Ready to review":"Cancelled. Previous reports are unchanged.");
                    return null;
                }
                if (worker.ExitCode!=0 || last=="") throw new IOException(error.Trim()==""?"The scanner stopped before returning a result.":error.Trim());
                return last;
            }
        } finally { worker=null; SetBusy(false); }
    }
    async void Scan() {
        try {
            var result=await Execute(ScanArgs());
            if (result==null) return;
            Switch(true,result);
            Status("Scan finished in "+elapsed.Elapsed.ToString(@"mm\:ss"));
            if (Checked("AutoOpen")) Open(Path.Combine(result,"report.html"));
        } catch (Exception e) { Error(e); }
    }
    async void Query(int offset) {
        try {
            string kind=new[]{"brief","search","config","routine"}[Choice("Kind").SelectedIndex];
            var args=new List<string>{kind,"--index",selected,"--offset",offset.ToString()};
            string term=Input("Query");
            if (kind=="brief") { if (term!="") args.AddRange(new[]{"--query",term}); }
            else if (term=="") { Status("Enter a search term or a target RVA."); return; }
            else args.Add(term);
            var result=await Execute(args);
            if (result==null) return;
            var data=json.Deserialize<Json>(result);
            var rows=((System.Collections.IEnumerable)data["rows"]).Cast<Json>().ToArray();
            Box("Results").Text=rows.Length==0 ? "No matches." : String.Join("\n\n",rows.Select(row=>
                String.Join("\n",row.Select(k=>k.Key+"    "+(k.Value is string ? k.Value : json.Serialize(k.Value))))));
            Box("Results").ScrollToHome();
            page=offset;
            next=data["next_offset"]==null ? -1 : Convert.ToInt32(data["next_offset"]);
            Btn("Back").IsEnabled=page>0;
            Btn("Next").IsEnabled=next>=0;
            Show("Paging",page>0 || next>=0);
            Status(rows.Length==0 ? "No matches" : "Results "+(page+1)+"–"+(page+rows.Length));
        } catch (Exception e) { Error(e); }
    }
}
