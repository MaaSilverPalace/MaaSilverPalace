using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Windows;

namespace MSA;

// The host is a copy of this installed single-file EXE. No shell, external
// updater, executable path or command line is taken from release metadata.
internal static class UpdateInstaller
{
    private const string Launcher = "MaaSilverPalace.exe";
    private const string Engine = "MaaSilverPalace.Engine.exe";
    private const string Prefix = ".msa-update-";
    private static string Root => Path.TrimEndingDirectorySeparator(AppContext.BaseDirectory);
    private static string Signal(string id, string step) => $@"Local\MaaSilverPalace-{id}-{step}";
    private static string UpdateLock(string root) => Signal(
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(root.ToUpperInvariant()))), "locked");

    internal static bool CanStart(string[] args)
    {
        if (!EventWaitHandle.TryOpenExisting(UpdateLock(Root), out var held)) return true;
        held.Dispose();
        if (args is not ["--after-update", var id, _, ..] || !Guid.TryParseExact(id, "N", out _) ||
            !EventWaitHandle.TryOpenExisting(Signal(id, "loaded"), out var expected)) return false;
        expected.Dispose();
        return true;
    }
    private static bool Same(string? a, string b) => string.Equals(a, b, StringComparison.OrdinalIgnoreCase);
    private static bool Packaged(string root) =>
        File.Exists(Path.Combine(root, Launcher)) && File.Exists(Path.Combine(root, "engine", Engine))
        && !File.Exists(Path.Combine(root, "MaaSilverPalace.dll"));

    private static void CheckOtherProcesses(string root)
    {
        foreach (string path in new[] { Path.Combine(root, Launcher), Path.Combine(root, "engine", Engine) })
        {
            foreach (var process in Process.GetProcessesByName(Path.GetFileNameWithoutExtension(path)))
            {
                using (process)
                {
                    if (process.Id == Environment.ProcessId) continue;
                    try
                    {
                        if (Same(process.MainModule?.FileName, path))
                            throw new IOException("此目录还有其他助手或执行器正在运行，请关闭后再试。");
                    }
                    catch (InvalidOperationException) { } // Process already exited.
                    catch (Win32Exception) when (process.HasExited) { }
                }
            }
        }
    }

    private static ProcessStartInfo StartInfo(string folder)
    {
        var info = new ProcessStartInfo(Path.Combine(folder, Launcher))
        {
            UseShellExecute = false, WorkingDirectory = folder
        };
        if (Environment.GetEnvironmentVariable("MSA_DATA") is { } data)
            info.Environment["MSA_DATA"] = Path.GetFullPath(data);
        return info;
    }

    private static void CheckRuntime(string stage)
    {
        // A visible window alone cannot confirm the bundled recognition engine
        // was included. Catch partial portable packages before closing the app.
        string runtime = Path.Combine(stage, "engine", "_internal");
        foreach (var relative in new[] { "base_library.zip", "maa/bin/MaaFramework.dll", "assets/dungeons.json" })
            if (new FileInfo(Path.Combine(runtime, relative)) is not { Exists: true, Length: > 0 })
                throw new InvalidDataException("更新包缺少执行器运行文件，已停止安装。");
    }

    internal static async Task PrepareAsync(UpdateRelease release, IProgress<string> progress,
        CancellationToken cancel, Action commit, HttpClient? client = null)
    {
        if (!Same(Environment.ProcessPath, Path.Combine(Root, Launcher)) || !Packaged(Root))
            throw new InvalidOperationException("原目录更新仅适用于完整的 Windows 便携版。请使用手动下载。");
        CheckOtherProcesses(Root);
        string id = Guid.NewGuid().ToString("N");
        string work = Path.Combine(Root, Prefix + id);
        string host = Path.Combine(work, "host");
        if (Path.Exists(work)) throw new IOException("更新暂存目录已存在。");
        Directory.CreateDirectory(work);
        bool handedOff = false;
        try
        {
            await UpdateDownload.PrepareAsync(release, Path.Combine(work, "stage"), progress, cancel, client);
            progress.Report("正在准备安装并重启助手…");
            await Task.Run(() =>
            {
                string stage = Path.Combine(work, "stage");
                UpdateFiles.Validate(Root, stage, Path.Combine(work, "backup"));
                CheckRuntime(stage);
                Directory.CreateDirectory(host);
                File.Copy(Path.Combine(Root, Launcher), Path.Combine(host, Launcher));
                foreach (string dll in Directory.EnumerateFiles(Root, "*_cor3.dll"))
                    File.Copy(dll, Path.Combine(host, Path.GetFileName(dll)));
                CheckOtherProcesses(Root);
            }, cancel);
            cancel.ThrowIfCancellationRequested();
            using var ready = new EventWaitHandle(false, EventResetMode.AutoReset, Signal(id, "ready"));
            using var go = new EventWaitHandle(false, EventResetMode.ManualReset, Signal(id, "go"));
            using var abort = new EventWaitHandle(false, EventResetMode.ManualReset, Signal(id, "abort"));
            var info = StartInfo(host);
            info.ArgumentList.Add("--apply-update");
            info.ArgumentList.Add(Environment.ProcessId.ToString());
            if (Environment.GetCommandLineArgs().Contains("--pc")) info.ArgumentList.Add("--pc");
            using var helper = Process.Start(info) ?? throw new IOException("无法启动更新程序。");
            try
            {
                bool started = await Task.Run(() => WaitHandle.WaitAny([ready, cancel.WaitHandle], 15000) == 0);
                cancel.ThrowIfCancellationRequested();
                if (!started || helper.HasExited) throw new IOException("更新程序未就绪，请稍后重试。");
                commit();
                go.Set();
                if (!ready.WaitOne(3000) || helper.HasExited)
                    throw new IOException("更新程序未确认接手，已取消安装。");
                handedOff = true;
            }
            finally
            {
                if (!handedOff)
                {
                    abort.Set();
                    await Task.Run(() => helper.WaitForExit(3000));
                }
            }
        }
        finally
        {
            if (!handedOff) await Task.Run(() => Clean(work));
        }
    }

    // The helper has no parameter for the target directory. It must be started
    // by the installed EXE with the matching, still-open synchronization events.
    internal static int ApplyFromHelper(string[] args)
    {
        var host = new DirectoryInfo(Root);
        var work = host.Parent;
        if (args.Length is < 2 or > 3 || !int.TryParse(args[1], out int pid) ||
            host.Name != "host" || work?.Parent == null || !work.Name.StartsWith(Prefix, StringComparison.Ordinal)
            || !Guid.TryParseExact(work.Name[Prefix.Length..], "N", out var token)) return 1;
        string root = work.Parent.FullName;
        string id = token.ToString("N");
        using var installing = new EventWaitHandle(false, EventResetMode.ManualReset, UpdateLock(root), out bool acquired);
        if (!acquired) return 1;
        try
        {
            using var parent = Process.GetProcessById(pid);
            if (!Same(parent.MainModule?.FileName, Path.Combine(root, Launcher)) || !Packaged(root)) return 1;
            using var ready = EventWaitHandle.OpenExisting(Signal(id, "ready"));
            using var go = EventWaitHandle.OpenExisting(Signal(id, "go"));
            using var abort = EventWaitHandle.OpenExisting(Signal(id, "abort"));
            ready.Set();
            if (WaitHandle.WaitAny([go, abort], 30000) != 0) return 1;
            ready.Set();
            for (int i = 0; !parent.WaitForExit(200); i++)
                if (abort.WaitOne(0) || i >= 300) return 1;
            if (abort.WaitOne(0)) return 1;
        }
        catch (Exception) { return 1; } // No confirmed handoff. Leave the installation intact.

        bool pc = args is [_, _, "--pc"];
        try
        {
            CheckOtherProcesses(root);
            CheckRuntime(Path.Combine(work.FullName, "stage"));
            UpdateFiles.Apply(root, Path.Combine(work.FullName, "stage"), Path.Combine(work.FullName, "backup"),
                () => Restart(root, id, pc));
            return 0;
        }
        catch (UpdateRollbackException ex)
        {
            MessageBox.Show(ex.Message, "助手更新需要手动恢复", MessageBoxButton.OK, MessageBoxImage.Error);
            return 2;
        }
        catch (Exception ex)
        {
            MessageBox.Show($"未完成更新，已保留旧版。\n{ex.Message}", "助手更新", MessageBoxButton.OK, MessageBoxImage.Warning);
            try
            {
                CheckOtherProcesses(root);
                Restart(root, id, pc);
            }
            catch (Exception error)
            {
                MessageBox.Show("请手动重新打开助手。\n" + error.Message, "助手更新");
            }
            return 1;
        }
    }

    private static void Restart(string root, string id, bool pc)
    {
        var info = StartInfo(root);
        info.ArgumentList.Add("--after-update");
        info.ArgumentList.Add(id);
        info.ArgumentList.Add(Environment.ProcessId.ToString());
        if (pc) info.ArgumentList.Add("--pc");
        using var loaded = new EventWaitHandle(false, EventResetMode.ManualReset, Signal(id, "loaded"));
        using var app = Process.Start(info) ?? throw new IOException("无法启动新版助手。");
        for (var i = 0; i < 150; i++)
        {
            if (loaded.WaitOne(200)) return;
            if (app.HasExited) throw new IOException("助手在显示主窗口前意外退出。");
        }
        // A live but slow process must not have files replaced underneath it.
        // Leave the backup in place until a successful startup is observed.
    }

    internal static bool OnWindowLoaded()
    {
        if (Environment.GetCommandLineArgs() is not [_, "--after-update", var id, var rawPid, ..] ||
            !Guid.TryParseExact(id, "N", out _) || !int.TryParse(rawPid, out int pid)) return false;
        string work = Path.Combine(Root, Prefix + id);
        try
        {
            var helper = Process.GetProcessById(pid);
            if (!Same(helper.MainModule?.FileName, Path.Combine(work, "host", Launcher)))
            {
                helper.Dispose();
                return false;
            }
            using var loaded = EventWaitHandle.OpenExisting(Signal(id, "loaded"));
            // Pin the process handle before signalling. A Process obtained by PID
            // cannot query ExitCode if the helper exits before the first open.
            _ = helper.SafeHandle;
            loaded.Set();
            _ = Task.Run(() =>
            {
                using (helper)
                {
                    try
                    {
                        if (helper.WaitForExit(30000) && helper.ExitCode is 0 or 1) Clean(work);
                    }
                    catch (Exception ex) when (ex is Win32Exception or InvalidOperationException)
                    {
                        DiagnosticLog.Write("无法确认更新程序已退出，保留临时目录 · " + ex.GetType().Name, "warning");
                    }
                }
            });
            return true;
        }
        catch (Exception)
        {
            DiagnosticLog.Write("更新重启确认超时，已保留备份 · " + work, "warning");
            return true;
        }
    }

    private static void Clean(string work)
    {
        try
        {
            if (Directory.Exists(work) && !File.GetAttributes(work).HasFlag(FileAttributes.ReparsePoint))
                Directory.Delete(work, recursive: true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            DiagnosticLog.Write("更新临时文件未能清理 · " + ex.GetType().Name);
        }
    }
}
