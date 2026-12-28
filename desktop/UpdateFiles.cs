using System.IO;

namespace MSA;

public sealed class UpdateRollbackException : IOException
{
    public string BackupDirectory { get; }

    internal UpdateRollbackException(string backupDirectory, Exception inner)
        : base($"更新失败，未能完整还原旧版。请保留备份并手动恢复：{backupDirectory}", inner)
    {
        BackupDirectory = backupDirectory;
    }
}

// The running launcher can inspect the plan without creating a backup.
// Only the detached updater executes it after the original process exits.
public static class UpdateFiles
{
    private const string Launcher = "MaaSilverPalace.exe";
    private const string Engine = "MaaSilverPalace.Engine.exe";
    private const string Prefix = ".msa-update-";
    private static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;

    // build.ps1 publishes a single-file WPF executable with five native libraries.
    // Only engine and docs are wholly owned trees. Never sweep the install root.
    private static readonly string[] Managed =
    [
        Launcher, "D3DCompiler_47_cor3.dll", "PenImc_cor3.dll", "PresentationNative_cor3.dll",
        "vcruntime140_cor3.dll", "wpfgfx_cor3.dll", "README.md", "engine", "docs"
    ];

    public static void Validate(string installRoot, string stagingDirectory, string backupDirectory) =>
        _ = BuildPlan(installRoot, stagingDirectory, backupDirectory);

    private static (string Root, string Stage, string Backup, string[] Files, List<string> Originals)
        BuildPlan(string installRoot, string stagingDirectory, string backupDirectory)
    {
        string root = FullPath(installRoot), stage = FullPath(stagingDirectory), backup = FullPath(backupDirectory);
        var work = Directory.GetParent(stage);
        if (work == null || !Paths.Equals(work.Parent?.FullName, root) ||
            !work.Name.StartsWith(Prefix, StringComparison.OrdinalIgnoreCase) ||
            !Guid.TryParseExact(work.Name[Prefix.Length..], "N", out _) ||
            !Paths.Equals(stage, Path.Combine(work.FullName, "stage")) ||
            !Paths.Equals(backup, Path.Combine(work.FullName, "backup")))
            throw new IOException("更新暂存目录或备份目录不属于当前安装目录。");

        CheckParents(stage);
        if (Attributes(backup) != null) throw new IOException("更新备份目录已存在，未覆盖。");
        ProtectData(root, work.FullName, Path.Combine(root, "user"));
        if (Environment.GetEnvironmentVariable("MSA_DATA") is { } data)
            ProtectData(root, work.FullName, FullPath(Path.GetFullPath(data)));

        var names = new HashSet<string>(Paths);
        foreach (string path in Directory.EnumerateFileSystemEntries(stage))
        {
            string name = Path.GetFileName(path);
            if (!Managed.Contains(name, Paths) || !names.Add(name))
                throw new IOException($"更新包包含不支持或重复的根目录条目：{name}");
        }
        if (!names.Contains(Launcher) || !names.Contains("engine"))
            throw new IOException("更新包缺少主程序或执行器。");

        var files = Managed.Where(names.Contains).ToArray();
        var originals = new List<string>();
        foreach (string name in files)
        {
            bool directory = name is "engine" or "docs";
            Inspect(Path.Combine(stage, name), directory);
            string current = Path.Combine(root, name);
            if (Attributes(current) == null) continue;
            Inspect(current, directory);
            originals.Add(name);
        }
        if (!originals.Contains(Launcher) || !File.Exists(Path.Combine(root, "engine", Engine)) ||
            !File.Exists(Path.Combine(stage, "engine", Engine)))
            throw new IOException("安装目录或更新包缺少主程序或执行器。");
        return (root, stage, backup, files, originals);
    }

    public static void Apply(string installRoot, string stagingDirectory, string backupDirectory, Action restart)
    {
        ArgumentNullException.ThrowIfNull(restart);
        // The package, user paths or installed files may have changed during handoff.
        var (root, stage, backup, files, originals) = BuildPlan(installRoot, stagingDirectory, backupDirectory);
        Directory.CreateDirectory(backup);
        var undo = new Stack<(string From, string To, string Name)>(files.Length * 2);
        void Swap(string from, string to, string name)
        {
            Move(from, to, name);
            undo.Push((to, from, name));
        }

        try
        {
            // Remove the launcher first and restore/install it last. This keeps
            // a concurrent launch from observing a mix of the two versions.
            foreach (string name in originals) Swap(root, backup, name);
            foreach (string name in files.Reverse()) Swap(stage, root, name);
            restart();
        }
        catch (Exception failure)
        {
            // Return new files to stage rather than deleting anything. Never
            // overwrite a path created concurrently, even during recovery.
            var errors = new List<Exception>();
            while (undo.TryPop(out var step))
            {
                try { Move(step.From, step.To, step.Name); }
                catch (Exception error) { errors.Add(error); }
            }
            if (errors.Count == 0) throw;
            errors.Insert(0, failure);
            throw new UpdateRollbackException(backup, new AggregateException(errors));
        }
    }

    private static string FullPath(string path)
    {
        if (!Path.IsPathFullyQualified(path) || path.StartsWith(@"\\?\") || path.StartsWith(@"\\.\"))
            throw new IOException("更新需要使用完整的本地目录路径。");
        string result = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        string suffix = result[Path.GetPathRoot(result)!.Length..];
        if (suffix.Contains(':') || suffix.Split(Path.DirectorySeparatorChar).Any(s => s.EndsWith('.') || s.EndsWith(' ')))
            throw new IOException("更新路径包含不安全的文件名。");
        return result;
    }

    private static bool Within(string path, string folder) =>
        Paths.Equals(path, folder) || path.StartsWith(
            Path.EndsInDirectorySeparator(folder) ? folder : folder + Path.DirectorySeparatorChar,
            StringComparison.OrdinalIgnoreCase);

    private static void ProtectData(string root, string work, string data)
    {
        if (Within(root, data) || Within(data, work) || Within(work, data) ||
            Managed.Any(name => Within(data, Path.Combine(root, name))))
            throw new IOException("数据目录与更新文件重叠，请先将 MSA_DATA 迁出程序文件目录。");
        CheckParents(data);
    }

    private static FileAttributes? Attributes(string path)
    {
        FileAttributes attributes;
        try { attributes = File.GetAttributes(path); }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
        if (attributes.HasFlag(FileAttributes.ReparsePoint))
            throw new IOException($"更新路径含链接或重解析点：{path}");
        return attributes;
    }

    internal static void CheckParents(string path)
    {
        // Check parents first so even a nested junction is never traversed.
        var parents = new Stack<string>();
        for (string? part = path; part != null; part = Path.GetDirectoryName(part)) parents.Push(part);
        foreach (var parent in parents)
            if (Attributes(parent) is { } attributes && !attributes.HasFlag(FileAttributes.Directory))
                throw new IOException($"更新目录被文件占用：{parent}");
    }

    private static void Inspect(string path, bool directory)
    {
        var pending = new Stack<(string Path, bool Directory)>();
        pending.Push((path, directory));
        while (pending.TryPop(out var item))
        {
            var attributes = Attributes(item.Path) ?? throw new IOException($"更新文件不存在：{item.Path}");
            if (attributes.HasFlag(FileAttributes.Directory) != item.Directory)
                throw new IOException($"更新目录与文件类型不匹配：{item.Path}");
            if (!item.Directory)
            {
                if (attributes.HasFlag(FileAttributes.ReadOnly)) throw new IOException($"更新文件为只读：{item.Path}");
                continue;
            }
            foreach (var child in new DirectoryInfo(item.Path).EnumerateFileSystemInfos())
                pending.Push((child.FullName, child is DirectoryInfo));
        }
    }

    private static void Move(string from, string to, string name)
    {
        CheckParents(from);
        CheckParents(to);
        string source = Path.Combine(from, name), target = Path.Combine(to, name);
        if (Attributes(source) == null || Attributes(target) != null)
            throw new IOException($"更新期间文件发生变化，未覆盖：{name}");
        if (name is "engine" or "docs") Directory.Move(source, target);
        else File.Move(source, target);
    }
}
