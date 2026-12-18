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

    public string PcLauncher { get; set; } = "";
    public string PlayerPath { get; set; } = "";
    public static readonly string Root = FindRoot();
    public static readonly string UserFolder = Environment.GetEnvironmentVariable("MSA_DATA")
        ?? Path.Combine(Root, "user");

    private static string FindRoot()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir != null; dir = dir.Parent)
        {
            if (File.Exists(Path.Combine(dir.FullName, "engine", "MSA.Engine.exe")) ||
                File.Exists(Path.Combine(dir.FullName, "msa", "__main__.py")))
                return dir.FullName;
        }
        return AppContext.BaseDirectory;
    }

    public async Task<string> Request(object request, Action<JsonElement> onEvent, CancellationToken cancel, bool launching=false)
    {
        var frozen = Path.Combine(Root, "engine", "MSA.Engine.exe");
        var packaged = File.Exists(frozen);
        var executable = packaged ? frozen : Path.Combine(Root, ".venv", "Scripts", "python.exe");
        if (!File.Exists(executable))
            throw new FileNotFoundException("未找到 MSA 执行器，请使用完整发布目录或运行开发环境初始化脚本。");
        var start = new ProcessStartInfo(executable, packaged ? "" : "-X utf8 -u -m msa")
        {
            WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardInput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        start.Environment["MSA_DATA"] = UserFolder;
        start.Environment["MSA_PIPE"] = "1";
        if(PcLauncher.Length>0) start.Environment["MSA_PC_LAUNCHER"]=PcLauncher;
        if(PlayerPath.Length>0) start.Environment["MSA_PLAYER_PATH"]=PlayerPath;
        using var process = new Process { StartInfo = start };
        cancel.ThrowIfCancellationRequested();
        process.Start();
        void Stop()
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: !launching); }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        }
        bool graceful = false;
        using var registration = cancel.Register(() =>
        {
            if (!graceful) { Stop(); return; }
            try { process.StandardInput.Close(); }
            catch (IOException) { Stop(); }
        });
        try
        {
            var errors = process.StandardError.ReadToEndAsync();
            var message = await Task.Run(() => JsonSerializer.Serialize(request), cancel);
            await process.StandardInput.WriteLineAsync(message.AsMemory(), cancel);
            await process.StandardInput.FlushAsync(cancel);
            graceful = true;
            string? outcome = null;
            while (await process.StandardOutput.ReadLineAsync(cancel) is { } line)
            {
                cancel.ThrowIfCancellationRequested();
                if (line.Length == 0 || line[0] != '{') continue;
                using var data = JsonDocument.Parse(line);
                var item = data.RootElement;
                if (item.Text("event") == "pc_focus")
                {
                    // Only the child we started may activate its verified window.
                    if (!process.HasExited) AllowSetForegroundWindow(process.Id);
                }
                else if (item.Text("event") == "end") outcome = item.Text("status");
                else onEvent(item);
            }
            await process.WaitForExitAsync(cancel);
            cancel.ThrowIfCancellationRequested();
            var err = await errors;
            if (outcome == null)
                throw new IOException("执行器异常退出。" + err.Split('\n', StringSplitOptions.RemoveEmptyEntries).LastOrDefault());
            return outcome;
        }
        finally
        {
            if (cancel.IsCancellationRequested && graceful && !process.HasExited)
                await Task.WhenAny(process.WaitForExitAsync(), Task.Delay(2200));
            Stop();
        }
    }
}

public static class Fields
{
    public static string Text(this JsonElement data, string key) =>
        data.TryGetProperty(key, out var value) ? value.GetString() ?? "" : "";
}
