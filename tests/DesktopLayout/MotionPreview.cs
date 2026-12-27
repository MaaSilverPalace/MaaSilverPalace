using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using MSA;

internal static class MotionPreview
{
    // The presentation surface is never shown. Keep the main window detached
    // so Loaded cannot connect to an emulator or trigger a schedule.
    public static void Run(Workspace vm, string output)
    {
        // Attaching the content to a presentation source changes its layout
        // lifetime. Keep that tree separate from the detached layout checks.
        var window = new MainWindow { DataContext = vm };
        var frame = (Grid)window.Content;
        const int width = 1000, height = 597;
        var folder = Directory.CreateDirectory(Path.Combine(output, "motion")).FullName;
        T Find<T>(string key) where T : FrameworkElement => (T)window.FindName(key);
        var overview = Find<RadioButton>("OverviewNav");
        var plans = Find<RadioButton>("PlanNav");
        var panel = Find<Plans>("PlansPage");
        var growth = (Growth)panel.FindName("GrowthPage");
        var home = Find<RadioButton>("HomeNav");
        var stageTab = (RadioButton)growth.FindName("Stages");
        bool animations = vm.Animations;
        panel.ShowCatalog("budget");
        vm.Online = true;
        vm.Busy = false;
        vm.Reserve = 20;
        vm.LiveColor = "#21906E";
        vm.NoteGrowth("");
        vm.Changed();
        window.Content = null;
        frame.DataContext = vm;
        frame.Width = width;
        frame.Height = height;
        frame.FontFamilyForPreview();
        Motion.Connect(frame);
        using var hidden = new HwndSource(new HwndSourceParameters("MSA layout test", width, height)
        {
            WindowStyle = 0, PositionX = 0, PositionY = 0
        });
        hidden.RootVisual = frame;
        var files = new List<string>();
        var frames = new List<RenderTargetBitmap>();
        void Draw(double duration)
        {
            frame.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
            if (window.IsLoaded) throw new InvalidOperationException("Main window loaded in preview");
            frame.Measure(new Size(width,height));
            frame.Arrange(new Rect(0,0,width,height));
            frame.UpdateLayout();
            var bitmap = new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
            bitmap.Render(frame);
            frames.Add(bitmap);
            var filename = $"frame-{files.Count:000}.png";
            files.Add("file '" + filename + "'\nduration " + duration.ToString("F3", CultureInfo.InvariantCulture));
        }
        void Change(Action action, double pause = .8)
        {
            action();
            var watch = Stopwatch.StartNew();
            while (watch.Elapsed.TotalMilliseconds < 245)
            {
                var then = watch.Elapsed;
                Draw(.024);
                var remaining = 20 - (int)(watch.Elapsed - then).TotalMilliseconds;
                if (remaining > 0) Thread.Sleep(remaining);
                var elapsed = Math.Clamp((watch.Elapsed - then).TotalSeconds, .012, .055);
                files[^1] = files[^1].Split('\n')[0] + "\nduration " + elapsed.ToString("F3", CultureInfo.InvariantCulture);
            }
            Draw(pause);
        }
        Draw(.02);
        Thread.Sleep(300);
        Draw(.02);
        frames.Clear();
        files.Clear();
        Draw(.9);
        Console.WriteLine($"System motion: {SystemParameters.ClientAreaAnimation}, offscreen: {frame.IsVisible}.");
        Change(() => { plans.IsChecked = true; panel.ShowCatalog("growth"); }, 1.1);
        Console.WriteLine($"Plans transform: {panel.RenderTransform.GetType().Name}");
        if (panel.IsVisible && SystemParameters.ClientAreaAnimation && panel.RenderTransform is not TranslateTransform)
            throw new InvalidOperationException("Page animation did not start");
        Change(() => stageTab.IsChecked = true);
        Change(growth.ResetFilter);
        Change(() => panel.ShowCharge());
        Change(() => Find<RadioButton>("TimerNav").IsChecked = true);
        Change(() => home.IsChecked = true);
        Change(() => Find<RadioButton>("OptionsTab").IsChecked = true,.45);
        Change(() => Find<RadioButton>("LogTab").IsChecked = true,.45);
        Change(() => overview.IsChecked = true);
        vm.Animations = false;
        plans.IsChecked = true;
        if (panel.Opacity != 1 || panel.RenderTransform is TranslateTransform { Y: not 0 })
            throw new InvalidOperationException("Motion disabled but still animating");
        files.Add($"file 'frame-{files.Count-1:000}.png'");
        File.WriteAllLines(Path.Combine(folder,"frames.txt"),files);
        for (var i = 0; i < frames.Count; i++)
        {
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(frames[i]));
            using var outputFile = File.Create(Path.Combine(folder,$"frame-{i:000}.png"));
            encoder.Save(outputFile);
        }
        Console.WriteLine($"Generated {files.Count-1} WPF animation frames.");
        hidden.RootVisual = null;
        vm.Animations = animations;
        window.Close();
    }

    private static void FontFamilyForPreview(this Grid frame)
    {
        TextBlock.SetFontFamily(frame, (FontFamily)Application.Current.FindResource("UI"));
        TextBlock.SetFontSize(frame,15);
        TextBlock.SetForeground(frame,(Brush)Application.Current.FindResource("Ink"));
        frame.Language = System.Windows.Markup.XmlLanguage.GetLanguage("zh-CN");
        frame.UseLayoutRounding = true;
    }
}
