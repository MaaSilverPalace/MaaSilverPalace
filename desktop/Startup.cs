using System.IO;

namespace MSA;

public sealed record Player(string Key, string Brand, string Index, string Name, bool Running, string Serial, string Path)
{
    public string Display => $"{Brand}   ·   {Name}   ·   {(Running ? "运行中" : "未启动")}";
    public string Description => $"{Brand}   ·   实例 {Index}\n{Path}";
}

public sealed record StartupSettings(int Platform=0, int Trigger=0, int Timeout=150, string Instance="",
    string ConsolePath="", string Launcher="", bool PcOnOpen=false, string LastSerial="");

public sealed partial class Workspace
{
    private const string StartupFile="startup.json";
    public StartupSettings Startup { get; private set; } = new();
    public string[] Platforms { get; } = ["安卓模拟器", "PC 国服", "手动 ADB"];
    public string[] Triggers { get; } = ["任务开始时", "打开 MSA 时", "仅手动启动"];
    public int[] BootTimeouts { get; } = [60,90,120,150,180,240,300];
    public bool IsPlayer => Startup.Platform==0;
    public bool IsPc => Startup.Platform==1;
    internal void UsePcForSession() => Startup=Startup with { Platform=1 };
    public bool IsAdministrator { get; } = IsElevated();
    public bool CanElevatePc => IsPc && !IsAdministrator && Idle;
    public string PcPermission => IsAdministrator ? "管理员权限已启用" : "当前为普通权限";
    private static bool IsElevated()
    {
        using var identity=System.Security.Principal.WindowsIdentity.GetCurrent();
        return new System.Security.Principal.WindowsPrincipal(identity)
            .IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator);
    }
    public bool IsAdb => Startup.Platform==2;
    public bool IsAndroid => !IsPc;
    public string StopLabel => IsPc ? "停止  F10" : "停止  Esc";
    public string PlatformLabel => IsPc ? "PC 国服" : "安卓国服";
    public bool AndroidIdle => IsAndroid && Idle;
    public bool PcReady => IsPc && Online && IsPcSerial(DeviceAddress);
    public static bool IsPcSerial(string serial) => serial.StartsWith("pc-cn-", StringComparison.Ordinal);
    public bool TaskIdle => Idle && (IsAndroid || PcReady);
    public string PcDisplay { get; set; } = "等待检测游戏窗口";
    public Player[] Players { get; private set; }=[];
    public Player? PlayerChoice { get; private set; }
    public bool CanConnectPlayer => IsPlayer && PlayerChoice!=null && Idle;
    public bool AutoBoot => IsPlayer && PlayerChoice!=null && Startup.Trigger!=2;
    public bool BoundPlayer(string serial) => serial.Length>0 && AutoBoot && PlayerChoice!.Key==Startup.Instance &&
        Startup.LastSerial==serial && (!Online || DeviceAddress==serial);
    public bool MatchesReplayDevice(Record record, string? connected)
    {
        if(!TaskIdle || string.IsNullOrWhiteSpace(record.Serial) || IsPc!=IsPcSerial(record.Serial)) return false;
        var bound=!string.IsNullOrWhiteSpace(record.Instance);
        if(bound && (!IsPlayer || PlayerChoice?.Key!=record.Instance || Startup.Instance!=record.Instance ||
            Startup.LastSerial!=record.Serial)) return false;
        if(Online) return connected==record.Serial && DeviceAddress==record.Serial;
        // Older records store only the ADB address. A reused port alone
        // cannot identify a stopped player that is safe to launch.
        return bound && connected==null && BoundPlayer(record.Serial) &&
            (PlayerChoice!.Serial.Length==0 || PlayerChoice.Serial==record.Serial);
    }
    // Read-only history may follow a stopped, previously connected instance.
    // Commands and permission checks always use the live ADB connection.
    private string HistorySerial => Online ? DeviceAddress :
        IsPlayer && PlayerChoice is { Running:false } p && Startup.Instance.Length>0 &&
        p.Key==Startup.Instance && (p.Serial.Length==0 || p.Serial==Startup.LastSerial)
            ? Startup.LastSerial : "";
    private string detectedPc="";
    public string LauncherPath => Startup.Launcher.Length>0 ? Startup.Launcher : detectedPc;
    public bool HasLauncher => IsPc && File.Exists(LauncherPath);
    public string PcPathLabel => HasLauncher ? LauncherPath : "未检测到启动器，请选择国服 Launcher.exe";
    public string PlayerHint => PlayerChoice is { } p ? $"实例 {p.Index}    ·    " +
        (p.Serial.Length>0 ? p.Serial : p.Running ? "等待 ADB 就绪" : "连接后自动识别 ADB 地址") :
        Players.Length==0 ? "未检测到实例，可手动选择模拟器管理程序，或改用手动 ADB。" :
        Startup.Instance.Length>0 ? "上次选择的实例不可用，请重新选择。" : "检测到多个实例，请选择要使用的模拟器。";
    public string StartupHint => Startup.Trigger switch
    {
        1 => "打开助手时启动并连接模拟器，日常任务仍需手动或定时触发。",
        2 => "仅在点击「启动并连接」时启动模拟器，任务不会自动启动模拟器。",
        _ => "开始任务时自动启动所选实例。已运行的实例会直接连接。"
    };
    public bool CanPrepare => AutoBoot && Tasks.Any(t=>t.Selected);
    private void LoadStartup()
    {
        try
        {
            if(LocalStore.Load<StartupSettings>(StartupFile) is {Platform: >=0 and <=2, Trigger: >=0 and <=2,
                ConsolePath:not null, Launcher:not null, LastSerial:not null, Instance:not null} saved &&
                BootTimeouts.Contains(saved.Timeout)) Startup=saved;
        }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("无法读取启动设置，已使用默认值","warning"); }
    }

    public void SaveStartup(StartupSettings settings)
    {
        if(Startup==settings) return;
        Startup=settings;
        try { LocalStore.Save(StartupFile,settings); }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("启动设置仅本次有效，请检查目录权限","warning"); }
        Changed();
    }

    public void SetPlayers(Player[] items)
    {
        Players=items;
        PlayerChoice=Startup.Instance.Length>0 ? items.FirstOrDefault(p=>p.Key==Startup.Instance)
            : items.Length==1 ? items[0] : null;
        Changed();
    }

    public void PickPlayer(Player p)
    {
        if(!Players.Contains(p) || PlayerChoice==p) return;
        PlayerChoice=p;
        SaveStartup(Startup with { Instance=p.Key, LastSerial="" });
        Changed();
    }

    public void PlayerConnected(Player p, string serial)
    {
        if(!IsPlayer || PlayerChoice?.Key!=p.Key) return;
        SaveStartup(Startup with { Instance=p.Key, LastSerial=serial });
        SetPlayers(Players.Select(item=>item.Key==p.Key ? item with {Running=true,Serial=serial} : item).ToArray());
    }

    public void SetPC(string path)
    {
        detectedPc=path;
        DeviceName="PC 国服";
        DeviceAddress="Windows";
        PcDisplay="等待检测游戏窗口";
        Phase=HasLauncher ? "已检测到《白银之城》国服启动器" : "请指定 PC 国服启动器";
        Changed();
    }
}
