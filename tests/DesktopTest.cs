// Render off screen. With two game folders and the example mod, also exercise the packaged engine.
using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

public static class DesktopTest {
    static Window window;
    static T Control<T>(string name) where T:class { return (T)window.FindName(name); }
    static void Check(bool value,string message) { if (!value) throw new Exception(message); }
    static void Click(string name) {
        var b=Control<Button>(name);
        Check(b.IsEnabled,name+" disabled");
        b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    static void Pump(int milliseconds) {
        var frame=new DispatcherFrame();
        var timer=new DispatcherTimer { Interval=TimeSpan.FromMilliseconds(milliseconds) };
        timer.Tick+=delegate {timer.Stop(); frame.Continue=false;};
        timer.Start();
        Dispatcher.PushFrame(frame);
    }
    static string Status() { return Control<TextBlock>("Status").Text; }
    static void Wait() {
        DateTime limit=DateTime.UtcNow.AddMinutes(6);
        string prev="";
        while (Control<ProgressBar>("Progress").Visibility==Visibility.Visible) {
            Check(DateTime.UtcNow<limit,"Timeout");
            if (prev!=Status()) { prev=Status();Console.WriteLine(prev); }
            Pump(200);
        }
        Console.WriteLine(Status());
    }
    static void Render(string file) {
        var view=(FrameworkElement)window.Content;
        var size=new Size(990,695);
        view.Measure(size);
        view.Arrange(new Rect(size));
        view.UpdateLayout();
        var bmp=new RenderTargetBitmap((int)size.Width,(int)size.Height,96,96,PixelFormats.Pbgra32);
        bmp.Render(view);
        var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bmp));
        using (var s=File.Create(file+".png")) encoder.Save(s);
    }

    [STAThread]
    public static int Main(string[] args) {
        try {
            var app=new Application();
            // Match Application.Run's UI synchronization context without showing a window.
            System.Threading.SynchronizationContext.SetSynchronizationContext(
                new DispatcherSynchronizationContext(Dispatcher.CurrentDispatcher));
            var gui=new Desktop(new string[0]);
            window=gui.Window;
            Check(Control<TextBox>("Output").Text==Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"Reports"),"Output default");
            if (!Directory.Exists(Control<TextBox>("Output").Text))
                Check(Control<UIElement>("Guide").Visibility==Visibility.Visible,"First run guide");
            Click("Help");
            Render("guide");
            Click("Prepare");
            var modes=Control<ComboBox>("Mode");
            Check(modes.SelectedIndex==2 && Control<CheckBox>("Assets").IsChecked==false,"Pre-update inventory");
            Click("Help");
            Click("Compare");
            Check(modes.SelectedIndex==0,"Post-update setup");
            Render("scan");
            var preset=Control<ComboBox>("Preset");
            preset.SelectedIndex=1;
            Check(Control<CheckBox>("Assets").IsChecked==true && Control<CheckBox>("Installed").IsChecked==false,"Asset scope");
            preset.SelectedIndex=2;
            Check(Control<CheckBox>("Assets").IsChecked==false && modes.SelectedIndex==1,"Native scope");
            preset.SelectedIndex=3;
            Check(Control<CheckBox>("Installed").IsChecked==true && Control<CheckBox>("Loader").IsChecked==false,"Comprehensive scope");
            foreach (string n in new[]{"Assets","Installed","AutoOpen","Loader","Preset","Mode","Watch","BuildID","Evidence","Start","Game"})
                Check(Control<FrameworkElement>(n).ToolTip!=null,n+" tooltip");
            modes.SelectedIndex=1;
            Check(preset.SelectedIndex==0,"Preset reset");
            Check(Control<UIElement>("BaseRow").Visibility==Visibility.Visible,"Previous game");
            Control<TextBox>("Game").Text=@"D:\Current game";
            Control<TextBox>("Baseline").Text=@"D:\Previous game";
            Control<ListBox>("Mods").Items.Add(@"D:\Dirtbike mod");
            Control<ListBox>("Evidence").Items.Add(@"D:\mark.zip");
            Control<ListBox>("Evidence").Items.Add(@"D:\test log.log");
            Control<ListBox>("Evidence").Items.Add(@"D:\test.dmp");
            Control<TextBox>("Watch").Text=@"D:\watch.json";
            Control<CheckBox>("Installed").IsChecked=true;
            Control<CheckBox>("Loader").IsChecked=true;
            var method=typeof(Desktop).GetMethod("ScanArgs",BindingFlags.Instance|BindingFlags.NonPublic);
            var flags=(System.Collections.Generic.List<string>)method.Invoke(gui,null);
            foreach(string flag in new[]{"--game","--baseline","--mod","--capture","--log","--dump","--watch","--installed-mods","--check-loader"})
                Check(flags.Contains(flag),"Missing "+flag);
            Control<Expander>("Extra").IsExpanded=true;
            Render("options");
            Control<CheckBox>("Assets").IsChecked=true;
            try { method.Invoke(gui,null); throw new Exception("Accepted watch without executable"); }
            catch(TargetInvocationException ex) { Check(ex.InnerException is ArgumentException,"Expected validation"); }
            Console.WriteLine("PASS desktop defaults, optional inputs and watch validation");
            if (args.Length==0) return 0;
            Check(args.Length==3,"Supply current game, previous game and example mod");
            gui=new Desktop(args);
            window=gui.Window;
            Control<ListBox>("Mods").Items.Add(args[2]);
            Control<CheckBox>("AutoOpen").IsChecked=false;
            Control<CheckBox>("Assets").IsChecked=true;
            Click("Start");
            Wait();
            Check(Control<TextBlock>("Previous").Text.Contains("27601761"),"Previous build");
            Check(Control<TextBlock>("Current").Text.Contains("27634278"),"Current build");
            Check(Control<TextBlock>("LatestVersion").Text.Contains("Offline"),"Unrequested GitHub lookup");
            Render("review");
            Click("Start");
            Wait();
            Check(Status().StartsWith("Scan finished"),"Completion");
            Check(Control<UIElement>("QueryBar").Visibility==Visibility.Visible,"Summary failed to load");
            Render("reports");
            string scan=(string)((ListBoxItem)Control<ListBox>("Scans").SelectedItem).Tag;
            Check(File.Exists(Path.Combine(scan,"report.html")),"HTML");
            Control<TextBox>("Query").Text="air_lean_back_dps2";
            Click("Find");
            Wait();
            Check(Control<TextBox>("Results").Text.Contains("Carries previous default"),"Override missing");
            Render("search");
            Control<ComboBox>("Kind").SelectedIndex=2;
            Click("Find");
            Wait();
            Check(Control<TextBox>("Results").Text.Contains("690"),"Config value missing");
            Control<ComboBox>("Kind").SelectedIndex=0;
            Control<TextBox>("Query").Clear();
            Click("Find");
            Wait();
            Click("Next");
            Wait();
            Check(Status().StartsWith("Results 9"),"Second page");
            Click("Back");
            Wait();
            Check(Status().StartsWith("Results 1–8"),"First page");
            Click("Reuse");
            Check(Control<TextBox>("Baseline").Text==scan,"Baseline reuse");
            var returning=new Desktop(new string[0]);
            Check(((UIElement)returning.Window.FindName("Form")).Visibility==Visibility.Visible,"Returning user scan page");
            Click("Start");
            Wait();
            Check(Control<TextBlock>("Comparison").Text.Contains("identical"),"Same build warning");
            Click("Edit");
            Wait();
            Check(Control<UIElement>("Form").Visibility==Visibility.Visible,"Return to settings");
            Click("Start");
            Wait();
            Click("Start");
            Pump(1200);
            Click("Start");
            Wait();
            Check(Status().StartsWith("Cancelled"),"Cancel");
            Click("Reports");
            Check(File.Exists(Path.Combine(scan,"report.html")),"Previous report missing");
            Console.WriteLine("PASS packaged desktop scan, override, query, baseline reuse and cancellation");
            return 0;
        } catch(Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }
}
