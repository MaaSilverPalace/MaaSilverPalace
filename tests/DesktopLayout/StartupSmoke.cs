using System.Windows;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Threading;
using MSA;

// Optional integration check. The harness sets MSA_DATA to a clean directory before
// constructing the window. Never submits game input or presses either launcher button.
internal static class StartupSmoke
{
    public static void Run(Application app,MainWindow window,Workspace vm,bool standby)
    {
        T Get<T>(string name) where T:DependencyObject => (T)window.FindName(name);
        vm.Monitoring=false;
        if(standby)
        {
            var instance=Environment.GetEnvironmentVariable("MSA_TEST_INSTANCE");
            var serial=Environment.GetEnvironmentVariable("MSA_TEST_SERIAL");
            if(string.IsNullOrEmpty(instance) || string.IsNullOrEmpty(serial))
                throw new ArgumentException("Expected a stopped MSA_TEST_INSTANCE with MSA_TEST_SERIAL.");
            vm.SaveStartup(new(Trigger:0,Instance:instance,LastSerial:serial));
            vm.Records.Add(new(DateTime.Now.ToString("s"),"test","已完成","00:10",
                [new("mail","邮件奖励","无需领取","没有附件","empty")],[],serial));
        }
        else vm.SaveStartup(new(Trigger:2));
        window.ShowActivated=false;
        window.ShowInTaskbar=false;
        window.Opacity=0;
        window.WindowStyle=WindowStyle.None;
        window.Left=-10000;
        Exception? failure=null;
        async Task Until(Func<bool> ready)
        {
            var deadline=DateTime.UtcNow.AddSeconds(55);
            do
            {
                await Task.Delay(120);
                if(!vm.Busy && ready()) return;
            } while(DateTime.UtcNow<deadline && vm.Busy);
            throw new InvalidOperationException($"Unexpected startup state {vm.Startup.Platform}, {vm.Phase}");
        }
        window.Loaded+=async (_,_) =>
        {
            try
            {
                if(standby)
                {
                    await Until(()=>vm.IsPlayer && !vm.Online && vm.PlayerChoice is {Running:false});
                    if(vm.RecentRun?.Serial!=vm.Startup.LastSerial || vm.CanReadWarrant || vm.CanPreview ||
                        vm.MainButton!="启动并运行" || !vm.LiveHint.Contains("上次连接") || vm.TodayCount=="—")
                        throw new InvalidOperationException("Stopped player did not restore the dashboard safely.");
                    Console.WriteLine("Startup detected stopped player. Offline history visible, game actions inactive.");
                    TestReview(window,vm);
                    return;
                }
                await Until(()=>vm.Online && vm.IsPlayer && vm.PlayerChoice?.Serial==vm.DeviceAddress);
                var first=vm.DeviceAddress;
                Get<RadioButton>("DeviceNav").IsChecked=true;
                Get<ComboBox>("TriggerPicker").SelectedIndex=0;
                Get<ComboBox>("BootTimeout").SelectedItem=120;
                if(!vm.AutoBoot || vm.Startup.Timeout!=120 || !vm.BoundPlayer(first))
                    throw new InvalidOperationException("Startup timing or auto-launch choice did not bind.");
                Console.WriteLine($"Connected {vm.PlayerChoice!.Brand} and saved timeout {vm.Startup.Timeout}.");
                var platform=Get<ComboBox>("PlatformPicker");
                platform.SelectedIndex=1;
                await Until(()=>vm.IsPc && !vm.AutoBoot && !vm.AndroidIdle && (!vm.Online || vm.PcReady));
                if(Environment.GetEnvironmentVariable("MSA_EXPECT_PC")=="1" &&
                    (!vm.PcReady || vm.DeviceAddress==first || !vm.TaskIdle || !vm.CanRunDaily ||
                     !vm.FarmEditable || vm.MainButton!="运行队列"))
                    throw new InvalidOperationException("PC tasks unavailable or bound to Android · "+vm.Phase);
                Console.WriteLine($"PC detected {vm.HasLauncher} · {vm.PcDisplay} · tasks {vm.TaskIdle}");
                platform.SelectedIndex=2;
                await Until(()=>vm.IsAdb && !vm.AutoBoot);
                Console.WriteLine($"ADB mode, {Get<ComboBox>("DevicePicker").Items.Count} devices.");
                platform.SelectedIndex=0;
                await Until(()=>vm.IsPlayer && vm.Online && vm.DeviceAddress==first);
                if(new Workspace().Startup!=vm.Startup)
                    throw new InvalidOperationException("Incorrect restored launch preference.");
                Console.WriteLine("Restored the same instance. Startup integration passed.");
            }
            catch(Exception ex) { failure=ex; }
            finally { window.Close(); }
        };
        app.Run(window);
        if(failure!=null) throw failure;
    }

    private static void TestReview(MainWindow window,Workspace vm)
    {
        var overview=(Overview)window.FindName("OverviewPage");
        var main=(Button)overview.FindName("DailyRun");
        var one=(Button)window.FindName("SingleStage");
        var prior=vm.RecentRun;
        var saved=vm.ClaimWarrant;
        var levels=vm.ClaimLevels;
        if(!vm.CanRunDaily || !main.IsEnabled) throw new InvalidOperationException("Daily review unavailable.");
        foreach(var start in new[] {main,one})
        foreach(var choice in new[]{"CancelRun","EditDaily"})
        {
            if(!start.IsEnabled) throw new InvalidOperationException("Disabled review button.");
            bool seen=false;
            Exception? error=null;
            // Run in ShowDialog's nested message pump. The only two actions
            // exercised here must return without ever launching the player.
            var check=window.Dispatcher.InvokeAsync(()=>
            {
                var dialog=window.OwnedWindows.OfType<DailyReview>().SingleOrDefault();
                if(dialog==null) return;
                try
                {
                    dialog.Opacity=0;
                    var single=start==one;
                    ((CheckBox)dialog.FindName("Warrant")).IsChecked=single || !saved;
                    ((CheckBox)dialog.FindName("Levels")).IsChecked=single || !levels;
                    if(dialog.ShowClaims==single ||
                       (single ? dialog.Selection is not {ClaimWarrant:false,ClaimLevels:false,ClaimMail:false,ClaimSign:false,ClaimEstate:false}
                               : dialog.Selection.ClaimWarrant==saved || dialog.Selection.ClaimLevels==levels) || vm.Busy || vm.Online ||
                       vm.PlayerChoice is not {Running:false})
                        throw new InvalidOperationException("Daily review started the player or ignored selection.");
                    var button=(Button)dialog.FindName(choice);
                    var peer=new ButtonAutomationPeer(button);
                    ((IInvokeProvider)peer.GetPattern(PatternInterface.Invoke)!).Invoke();
                    seen=true;
                }
                catch(Exception ex) { error=ex; dialog.Close(); }
            },DispatcherPriority.Loaded);
            start.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if(!seen) check.Abort();
            if(error!=null) throw error;
            if(!seen || vm.Busy || vm.Online || vm.ClaimWarrant!=saved || vm.ClaimLevels!=levels || vm.TimerEnabled ||
               vm.RecentRun!=prior || vm.PlayerChoice is not {Running:false} ||
               (choice=="EditDaily" && ((RadioButton)window.FindName("DailyBattleTab")).IsChecked!=true))
                throw new InvalidOperationException("Daily review cancel/settings changed execution or defaults.");
        }
        Console.WriteLine("Daily and single-stage review cancel and settings left player off and options unchanged.");
    }
}
