using Microsoft.Win32;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class MainWindow
{
    private Task<string> Scan(string address="", bool opening=false)
    {
        worker.PlayerPath=vm.Startup.ConsolePath;
        if(vm.IsAdb) return ScanAdb(address);
        return Perform("正在检测启动目标…",async ct=>
        {
            ResetDevice();
            var result=await worker.Request(new { op="players",pc=vm.IsPc },e=>
            {
                if(e.Text("event")=="players")
                    vm.SetPlayers(e.GetProperty("items").Deserialize<Player[]>(Workspace.JsonOptions) ?? []);
                else if(e.Text("event")=="pc") vm.SetPC(e.Text("path"));
                else Handle(e);
            },ct);
            if(result!="done") return result;
            if(vm.IsPc)
            {
                vm.Log(vm.Phase);
                worker.PcLauncher=vm.LauncherPath;
                var display=await ReadPcDisplay(ct);
                if(display=="done" && opening && vm.Startup.PcOnOpen && vm.HasLauncher && !Environment.GetCommandLineArgs().Contains("--pc-probe")) LaunchPC(ct);
                return display;
            }
            if(vm.PlayerChoice is not { } target)
            {
                vm.Phase=vm.PlayerHint;
                vm.Log(vm.Phase,"warning");
                if(vm.Players.Length>1) ShowConnection();
                return "done";
            }
            if(opening && vm.Startup.Trigger==1) return await ConnectPlayer(target,ct,true);
            if(target.Running && target.Serial.Length>0) return await ConnectPlayer(target,ct,false);
            Standby(target);
            return "done";
        },vm.Startup.Timeout+60);
    }

    private void Standby(Player p)
    {
        vm.DeviceName=p.Name;
        vm.Phase=p.Running ? "模拟器正在启动，请等待连接" :
            vm.AutoBoot ? "已检测到模拟器，开始任务时自动启动" : "模拟器未运行，请点击「启动并连接」";
        vm.Log(vm.Phase);
        vm.Changed();
    }

    private async Task<string> ConnectPlayer(Player p,CancellationToken ct,bool launch,string? requiredSerial=null)
    {
        var seconds=launch ? vm.Startup.Timeout : 30;
        ResetDevice();
        vm.DeviceName=p.Name;
        vm.Changed();
        Device? connected=null;
        var response=await worker.Request(new { op="boot",key=p.Key,seconds,launch },e=>
        {
            if(e.Text("event")=="connected" && e.Text("key")==p.Key && e.Text("serial").Length>0)
                connected=new Device(e.Text("serial"),e.Text("name"));
            else if(e.Text("event")=="boot")
            {
                vm.Phase=e.Text("message");
                SetLiveText(vm.Phase);
                vm.Changed();
            }
            else Handle(e);
        },ct,launching:true);
        ct.ThrowIfCancellationRequested();
        if(response!="done") return response;
        if(connected==null || vm.PlayerChoice?.Key!=p.Key) throw new InvalidDataException("启动结果与所选实例不一致。");
        if(requiredSerial!=null && requiredSerial!=connected.Serial)
            throw new InvalidDataException("实例地址与原任务绑定的设备不符，本次已停止，请重新绑定。");
        var result=await ReadDevice(connected,ct);
        if(result=="done") vm.PlayerConnected(p,connected.Serial);
        return result;
    }

    private async void PlatformChanged(object sender,SelectionChangedEventArgs e)
    {
        if(!IsLoaded || vm.Busy || PlatformPicker.SelectedIndex is not (>=0 and <=2)) return;
        int mode=PlatformPicker.SelectedIndex;
        if(mode==vm.Startup.Platform) return;
        vm.SaveStartup(vm.Startup with { Platform=mode });
        ConnectionScroll.ScrollToTop();
        if (mode==1 && RequestPcAdmin()) return;
        // Selecting the input platform is not an instruction to change display settings.
        await Scan();
    }

    private async void PlayerChanged(object sender,SelectionChangedEventArgs e)
    {
        if(!IsLoaded || vm.Busy || !vm.IsPlayer || PlayerPicker.SelectedItem is not Player p || p==vm.PlayerChoice) return;
        await Perform("正在切换实例…",async ct=>
        {
            ResetDevice();
            vm.PickPlayer(p);
            if(p.Running && p.Serial.Length>0) return await ConnectPlayer(p,ct,false);
            Standby(p);
            return "done";
        },60);
    }

    private void StartupEdited(object sender,SelectionChangedEventArgs e)
    {
        if(!IsLoaded || vm.Busy) return;
        if(sender==TriggerPicker && TriggerPicker.SelectedIndex is >=0 and <=2)
            vm.SaveStartup(vm.Startup with {Trigger=TriggerPicker.SelectedIndex});
        if(sender==BootTimeout && BootTimeout.SelectedItem is int seconds)
            vm.SaveStartup(vm.Startup with {Timeout=seconds});
        if(!vm.Online && vm.IsPlayer && vm.PlayerChoice is { } p) Standby(p);
    }

    private void PcOnOpenChanged(object sender,RoutedEventArgs e) =>
        vm.SaveStartup(vm.Startup with {PcOnOpen=PcOnOpen.IsChecked==true});

    private async void BrowseProgram(object sender,RoutedEventArgs e)
    {
        if(vm.Busy) return;
        var dialog=new OpenFileDialog
        {
            Title=vm.IsPc ? "选择白银之城国服启动器" : "选择模拟器管理程序",
            Filter=vm.IsPc ? "国服启动器|Launcher.exe" :
                "模拟器管理程序|MuMuManager.exe;ldconsole.exe;dnconsole.exe;NoxConsole.exe;memuc.exe;HD-Player.exe",
            CheckFileExists=true,Multiselect=false
        };
        if(dialog.ShowDialog(this)!=true) return;
        var path=dialog.FileName;
        if(!Path.IsPathFullyQualified(path) || path.StartsWith(@"\\",StringComparison.Ordinal))
        {
            Fail("请选择本机安装目录中的程序。");
            return;
        }
        if(vm.IsPc)
        {
            if(!IsLauncher(path)) { Fail("请选择白银之城国服目录下的 Launcher.exe。"); return; }
            vm.SaveStartup(vm.Startup with { Launcher=path, PcOnOpen=false });
        }
        else
        {
            string[] names=["MuMuManager.exe","ldconsole.exe","dnconsole.exe","NoxConsole.exe","memuc.exe","HD-Player.exe"];
            if(!names.Contains(Path.GetFileName(path),StringComparer.OrdinalIgnoreCase))
            { Fail("请选择受支持的模拟器管理程序。"); return; }
            vm.SaveStartup(vm.Startup with { ConsolePath=path,Instance="",LastSerial="" });
        }
        await Scan();
    }

    private async void ResetProgram(object sender,RoutedEventArgs e)
    {
        if(vm.Busy) return;
        vm.SaveStartup(vm.IsPc ? vm.Startup with {Launcher="",PcOnOpen=false} :
            vm.Startup with {ConsolePath="",Instance="",LastSerial=""});
        await Scan();
    }

    private Task<string> ReadPcDisplay(CancellationToken ct) =>
        worker.Request(new {op="pc_display"}, e=>
        {
            if(e.Text("event")!="pc_status") { Handle(e); return; }
            var serial=e.Text("serial");
            if(!vm.IsPc || !Workspace.IsPcSerial(serial))
                throw new InvalidDataException("PC 安装目录未核实");
            device=new Device(serial,"PC 国服");
            vm.DeviceAddress=serial;
            vm.DeviceName="PC 国服";
            vm.Android="Windows";
            vm.GameVersion="PC 国服";
            vm.Resolution=e.Text("size").Replace("x"," × ");
            vm.Foreground=e.Text("mode")=="未启动" ? "未启动" :
                e.GetProperty("foreground").GetBoolean() ? "前台运行" : "未在前台";
            vm.PcDisplay=e.Text("mode")+"  ·  "+vm.Resolution;
            if(e.TryGetProperty("capabilities",out var capabilities))
                ReadPcCapabilities(capabilities);
            var warning=e.Text("warning");
            if(warning.Length>0)
            {
                DeviceHint.Text=warning;
                vm.Log(warning,"warning");
            }
            vm.Phase=e.Text("message");
            vm.DeviceConnected();
            vm.RefreshActivities();
            vm.Log(vm.Phase);
            vm.Changed();
        },ct);

    private void ReadPcCapabilities(JsonElement status)
    {
        if (!vm.IsPc || vm.PcCapability==status.Text("message")) return;
        vm.PcCapability=status.Text("message");
        vm.Changed(nameof(Workspace.PcCapability));
        if (!status.GetProperty("battleReady").GetBoolean()) vm.Log(vm.PcCapability,"warning");
    }

    private bool RequestPcAdmin()
    {
        if (!vm.CanElevatePc || closing || active!=null) return false;
        var path=Environment.ProcessPath;
        // Only relaunch this app, never a development host or a user-selected program.
        if (path==null || !string.Equals(Path.GetFileName(path),"MaaSilverPalace.exe",StringComparison.OrdinalIgnoreCase))
            return false;
        try
        {
            if (!vm.SaveSettings()) throw new IOException("无法保存任务设置，已保留当前窗口。");
            SaveWindowSize();
            var start=new ProcessStartInfo(path)
            {
                UseShellExecute=true, Verb="runas", WorkingDirectory=AppContext.BaseDirectory
            };
            start.ArgumentList.Add("--pc");
            start.ArgumentList.Add("--pc-restarted");
            if (Environment.GetCommandLineArgs().Contains("--pc-probe"))
                start.ArgumentList.Add("--pc-probe");
            using var elevated=Process.Start(start) ?? throw new IOException("未能重新启动 MaaSilverPalace。");
            Close();
            return true;
        }
        catch (Win32Exception ex) when (ex.NativeErrorCode==1223)
        {
            DeviceHint.Text="已取消 Windows 授权，助手继续以普通权限运行。";
            vm.Log(DeviceHint.Text,"warning");
        }
        catch (Exception ex) when (ex is IOException or Win32Exception or InvalidOperationException)
        {
            Fail("管理员启动失败，保留当前窗口。"+ex.Message);
        }
        return false;
    }

    private async void RestorePcDisplay(object sender, RoutedEventArgs e)
    {
        if(!vm.PcReady || vm.Busy) return;
        var serial=vm.DeviceAddress;
        await Perform("正在核实游戏已退出并恢复分辨率…", ct=>worker.Request(
            new { op="pc_restore_display", pc=true, serial }, Handle, ct), 45);
    }

    private void ElevatePc(object sender, RoutedEventArgs e) => RequestPcAdmin();

    private async void ProbePcClick(object sender, RoutedEventArgs e)
    {
        if (vm.PcReady && !vm.Busy) await ProbePc();
    }

    private Task<string> ProbePc()
    {
        return Perform("正在检测 PC 国服窗口和画面…",ct=>worker.Request(
            new {op="pc_probe",serial=vm.DeviceAddress},Handle,ct),185);
    }

    private static bool IsLauncher(string path) => Path.IsPathFullyQualified(path) &&
        !path.StartsWith(@"\\",StringComparison.Ordinal) &&
        string.Equals(Path.GetFileName(path),"Launcher.exe",StringComparison.OrdinalIgnoreCase) && File.Exists(path);

    private string LaunchPC(CancellationToken ct)
    {
        var path=vm.LauncherPath;
        if(!vm.IsPc || !IsLauncher(path)) throw new FileNotFoundException("请先选择《白银之城》PC 国服启动器。");
        ct.ThrowIfCancellationRequested();
        bool running=false;
        foreach(var candidate in Process.GetProcessesByName("Launcher"))
        {
            using var process=candidate;
            try { running |= string.Equals(process.MainModule?.FileName,path,StringComparison.OrdinalIgnoreCase); }
            catch(Exception ex) when(ex is Win32Exception or InvalidOperationException) { }
        }
        if(!running)
        {
            using var process=Process.Start(new ProcessStartInfo(path)
            {
                WorkingDirectory=Path.GetDirectoryName(path)!,UseShellExecute=true
            }) ?? throw new IOException("无法打开国服启动器。");
        }
        vm.Phase=running ? "PC 国服启动器已在运行" : "已启动 PC 国服启动器";
        vm.Log(vm.Phase,"ok");
        return "done";
    }

    private Task<string> OpenPC()
    {
        if(!vm.HasLauncher) { ShowConnection(); return Task.FromResult("manual"); }
        return Perform("正在打开 PC 国服启动器…",ct=>Task.FromResult(LaunchPC(ct)));
    }

    private async void StartTarget(object sender,RoutedEventArgs e)
    {
        if(vm.Busy) return;
        if(vm.IsPc) await OpenPC();
        else if(vm.IsPlayer && vm.PlayerChoice is { } p)
            await Perform("正在连接模拟器…",ct=>ConnectPlayer(p,ct,true),vm.Startup.Timeout+45);
    }
}
