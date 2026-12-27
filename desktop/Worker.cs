using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace MSA;

public sealed class Worker
{
    [DllImport("user32.dll")]
    private static extern bool AllowSetForegroundWindow(int processId);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern nint CreateJobObjectW(nint lpJobAttributes, string? lpName);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(nint hJob, int infoType, ref JobObjectExtendedLimitInformation info, uint length);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(nint hJob, nint hProcess);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(nint handle);

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectBasicLimitInformation
    {
        public long PerProcessUserTimeLimit;
        public long PerJobUserTimeLimit;
        public uint LimitFlags;
        public nuint MinimumWorkingSetSize;
        public nuint MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public nuint Affinity;
        public uint PriorityClass;
        public uint SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters
    {
        public ulong ReadOperationCount;
        public ulong WriteOperationCount;
        public ulong OtherOperationCount;
        public ulong ReadTransferCount;
        public ulong WriteTransferCount;
        public ulong OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectExtendedLimitInformation
    {
        public JobObjectBasicLimitInformation BasicLimitInformation;
        public IoCounters IoInfo;
        public nuint ProcessMemoryLimit;
        public nuint JobMemoryLimit;
        public nuint PeakProcessMemoryUsed;
        public nuint PeakJobMemoryUsed;
    }

    private const int JobObjectExtendedLimitInformationClass = 9;
    private const uint JobObjectLimitBreakawayOk = 0x00000800;
    private const uint JobObjectLimitKillOnJobClose = 0x00002000;

    private static readonly nint WorkerJob = CreateWorkerJob();

    private static nint CreateWorkerJob()
    {
        var job = CreateJobObjectW(0, null);
        if (job == 0) return 0;
        var info = new JobObjectExtendedLimitInformation
        {
            BasicLimitInformation = new JobObjectBasicLimitInformation
            {
                LimitFlags = JobObjectLimitKillOnJobClose | JobObjectLimitBreakawayOk
            }
        };
        if (!SetInformationJobObject(job, JobObjectExtendedLimitInformationClass, ref info,
                (uint)Marshal.SizeOf<JobObjectExtendedLimitInformation>()))
        {
            CloseHandle(job);
            return 0;
        }
        return job;
    }

    private sealed class ActiveRun(Process process, bool launching)
    {
        public Process Process { get; } = process;
        public bool Launching { get; } = launching;
        public volatile bool Graceful;
    }

    private readonly object activeLock = new();
    private readonly HashSet<ActiveRun> activeRuns = [];

    public string PcLauncher { get; set; } = "";
    public string PlayerPath { get; set; } = "";
    public static readonly string Root = FindRoot();
    public static readonly string UserFolder = Environment.GetEnvironmentVariable("MSA_DATA")
        ?? Path.Combine(Root, "user");

    private static string FindRoot()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir != null; dir = dir.Parent)
        {
            if (File.Exists(Path.Combine(dir.FullName, "engine", "MaaSilverPalace.Engine.exe")) ||
                File.Exists(Path.Combine(dir.FullName, "msa", "__main__.py")))
                return dir.FullName;
        }
        return AppContext.BaseDirectory;
    }

    private static void TryCloseInput(Process process)
    {
        try { process.StandardInput.Close(); }
        catch (Exception ex) when (ex is IOException or ObjectDisposedException or InvalidOperationException) { }
    }

    private static void TryKill(Process process, bool entireProcessTree)
    {
        try { if (!process.HasExited) process.Kill(entireProcessTree); }
        catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or ObjectDisposedException) { }
    }

    private static bool TryHasExited(Process process)
    {
        try { return process.HasExited; }
        catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or ObjectDisposedException) { return true; }
    }

    public void Shutdown(int graceMs = 500)
    {
        ActiveRun[] snapshot;
        lock (activeLock) snapshot = [.. activeRuns];
        if (snapshot.Length == 0) return;
        foreach (var run in snapshot)
        {
            if (run.Graceful) TryCloseInput(run.Process);
            else TryKill(run.Process, entireProcessTree: !run.Launching);
        }
        var deadline = Stopwatch.GetTimestamp() + (long)(Math.Max(0, graceMs) * (Stopwatch.Frequency / 1000.0));
        foreach (var run in snapshot)
        {
            if (TryHasExited(run.Process)) continue;
            var remainingMs = (int)Math.Max(0, (deadline - Stopwatch.GetTimestamp()) * 1000 / Stopwatch.Frequency);
            if (remainingMs > 0)
            {
                try { run.Process.WaitForExit(remainingMs); }
                catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or ObjectDisposedException) { }
            }
            if (!TryHasExited(run.Process))
            {
                TryKill(run.Process, entireProcessTree: !run.Launching);
                try { run.Process.WaitForExit(150); }
                catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or ObjectDisposedException) { }
            }
        }
    }

    internal static object ReviewRequest(ActivityEntry entry, bool pc, bool fastCapture, AutomationTiming timing,
        bool archive=false) =>
        new
        {
            op="activity", mode=archive ? "archive" : "check", serial=entry.Serial, token=entry.Id, pc, fastCapture, timing,
            mission=new { tab=entry.Task.Tab, name=entry.Task.Name, progress=entry.Task.Progress }
        };

    public async Task<string> Request(object request, Action<JsonElement> onEvent, CancellationToken cancel, bool launching=false)
    {
        var frozen = Path.Combine(Root, "engine", "MaaSilverPalace.Engine.exe");
        var packaged = File.Exists(frozen);
        var executable = packaged ? frozen : Path.Combine(Root, ".venv", "Scripts", "python.exe");
        if (!File.Exists(executable))
            throw new FileNotFoundException("未找到 MaaSilverPalace 执行器，请使用完整发布目录或运行开发环境初始化脚本。");
        var start = new ProcessStartInfo(executable, packaged ? "" : "-X utf8 -u -m msa")
        {
            WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardInput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        start.Environment["MSA_DATA"] = UserFolder;
        start.Environment["MSA_PIPE"] = "1";
        start.Environment["MSA_VERSION"] = typeof(Worker).Assembly.GetName().Version?.ToString(3) ?? "unknown";
        start.Environment["MSA_DESKTOP_PID"] = Environment.ProcessId.ToString();
        if(PcLauncher.Length>0) start.Environment["MSA_PC_LAUNCHER"]=PcLauncher;
        if(PlayerPath.Length>0) start.Environment["MSA_PLAYER_PATH"]=PlayerPath;
        using var process = new Process { StartInfo = start };
        var run = new ActiveRun(process, launching);
        void Stop() => TryKill(process, entireProcessTree: !launching);
        // Starting the packaged engine can block the dispatcher during a platform switch.
        var message = await Task.Run(() =>
        {
            var json = JsonSerializer.Serialize(request);
            cancel.ThrowIfCancellationRequested();
            process.Start();
            if (WorkerJob != 0)
            {
                try { AssignProcessToJobObject(WorkerJob, process.Handle); }
                catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or ObjectDisposedException) { }
            }
            lock (activeLock) activeRuns.Add(run);
            // The window may have closed while Windows was starting the process.
            if (cancel.IsCancellationRequested) Stop();
            return json;
        }, cancel);
        using var registration = cancel.Register(() =>
        {
            if (!run.Graceful) { Stop(); return; }
            try { process.StandardInput.Close(); }
            catch (IOException) { Stop(); }
            catch (ObjectDisposedException) { }
            catch (InvalidOperationException) { }
        });
        Task<string>? errors = null;
        try
        {
            errors = process.StandardError.ReadToEndAsync();
            await process.StandardInput.WriteLineAsync(message.AsMemory(), cancel);
            await process.StandardInput.FlushAsync(cancel);
            run.Graceful = true;
            string? outcome = null;
            while (await process.StandardOutput.ReadLineAsync(cancel) is { } line)
            {
                cancel.ThrowIfCancellationRequested();
                if (line.Length == 0 || line[0] != '{') continue;
                JsonDocument data;
                try { data = JsonDocument.Parse(line); }
                catch (JsonException) { continue; }
                using (data)
                {
                    var item = data.RootElement;
                    if (item.Text("event") == "pc_focus")
                    {
                        // Only the child we started may activate its verified window.
                        if (!TryHasExited(process)) AllowSetForegroundWindow(process.Id);
                    }
                    else if (item.Text("event") == "end") outcome = item.Text("status");
                    else onEvent(item);
                }
            }
            await process.WaitForExitAsync(cancel);
            cancel.ThrowIfCancellationRequested();
            var err = await errors;
            if (outcome == null)
            {
                DiagnosticLog.Warn($"执行器未返回结束状态 · exit={process.ExitCode}\n{DiagnosticPrivacy.Summary(err, 2048)}");
                throw new IOException("执行器异常退出。" + err.Split('\n', StringSplitOptions.RemoveEmptyEntries).LastOrDefault());
            }
            return outcome;
        }
        finally
        {
            if (cancel.IsCancellationRequested && run.Graceful && !TryHasExited(process))
                await Task.WhenAny(process.WaitForExitAsync(), Task.Delay(2200));
            Stop();
            lock (activeLock) activeRuns.Remove(run);
            if (errors != null)
                _ = errors.ContinueWith(static t => _ = t.Exception, TaskContinuationOptions.OnlyOnFaulted);
        }
    }
}

public static class Fields
{
    public static string Text(this JsonElement data, string key) =>
        data.TryGetProperty(key, out var value) ? value.GetString() ?? "" : "";
}
