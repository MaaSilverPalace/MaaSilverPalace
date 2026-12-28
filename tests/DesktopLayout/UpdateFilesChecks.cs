using System.IO;
using MSA;

// Synthetic portable installations only. No worker, network or process launches.
internal static class UpdateFilesChecks
{
    private const string Main = "MaaSilverPalace.exe";
    private const string Engine = "engine/MaaSilverPalace.Engine.exe";
    private const string Library = "PenImc_cor3.dll";
    private const string Added = "wpfgfx_cor3.dll";

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static T Throws<T>(Action action) where T : Exception
    {
        try { action(); }
        catch (T error) { return error; }
        throw new InvalidOperationException($"Expected {typeof(T).Name}.");
    }

    private sealed class Install : IDisposable
    {
        private readonly DirectoryInfo temp = Directory.CreateTempSubdirectory("MSA-update-tests-");
        public string Root { get; }
        public string Work { get; }
        public string Stage => Path.Combine(Work, "stage");
        public string Backup => Path.Combine(Work, "backup");

        public Install()
        {
            Root = Path.Combine(temp.FullName, "助手 安装目录");
            Work = Path.Combine(Root, $".msa-update-{Guid.NewGuid():N}");
            Environment.SetEnvironmentVariable("MSA_DATA", Path.Combine(Root, "engine-saves"));
            foreach (string name in new[] { Main, Engine, Library, "README.md" })
            {
                Write(Root, name, "old");
                Write(Stage, name, "new");
            }
            Write(Root, "engine/_internal/old.pyd", "old");
            Write(Root, "docs/old.md", "old");
            Write(Stage, "engine/_internal/new.pyd", "new");
            Write(Stage, "docs/usage.md", "new");
            Write(Stage, Added, "new");
            Write(Work, "host/" + Main, "helper");
            foreach (string name in Personal) Write(Root, name, "untouched");
        }

        private static readonly string[] Personal =
            ["user/settings.json", "engine-saves/history.json", "extra.dll", "notes/local.txt"];

        public void Apply(Action restart) => UpdateFiles.Apply(Root, Stage, Backup, restart);
        public void Dispose() => temp.Delete(recursive: true);

        public void Unchanged()
        {
            foreach (string name in Personal) Content(Root, name, "untouched");
            Content(Work, "host/" + Main, "helper");
        }

        public void Restored()
        {
            Unchanged();
            foreach (string name in new[] { Main, Engine, Library, "README.md" })
            {
                Content(Root, name, "old");
                Content(Stage, name, "new");
            }
            Content(Root, "engine/_internal/old.pyd", "old");
            Content(Root, "docs/old.md", "old");
            Content(Stage, Added, "new");
            Check(!File.Exists(Path.Combine(Root, Added)), "New native library survived rollback.");
        }

        public void Updated()
        {
            Unchanged();
            foreach (string name in new[] { Main, Engine, Library, "README.md" })
            {
                Content(Root, name, "new");
                Content(Backup, name, "old");
            }
            Content(Root, "engine/_internal/new.pyd", "new");
            Content(Root, "docs/usage.md", "new");
            Content(Root, Added, "new");
            Check(!File.Exists(Path.Combine(Root, "engine/_internal/old.pyd")) &&
                  !File.Exists(Path.Combine(Root, "docs/old.md")), "Stale files were merged into a new version.");
        }
    }

    private static void Write(string root, string relative, string text)
    {
        string path = Path.Combine(root, relative);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, text);
    }

    private static void Content(string root, string relative, string expected) =>
        Check(File.ReadAllText(Path.Combine(root, relative)) == expected, $"Unexpected contents of {relative}.");

    private static void Reject(Install setup)
    {
        bool launched = false;
        var error = Throws<Exception>(() => setup.Apply(() => launched = true));
        Check(!launched && (error is IOException or UnauthorizedAccessException) && error is not UpdateRollbackException,
            $"Unsafe update or unexpected exception: {error}");
    }

    public static void Run()
    {
        string? saved = Environment.GetEnvironmentVariable("MSA_DATA");
        try
        {
            using (var setup = new Install())
            {
                UpdateFiles.Validate(setup.Root, setup.Stage, setup.Backup);
                Check(!Directory.Exists(setup.Backup), "Preflight created a backup.");
                setup.Restored();
                int launches = 0;
                setup.Apply(() => { setup.Updated(); launches++; });
                Check(launches == 1, "New launcher must start exactly once.");
                setup.Updated();
            }

            using (var setup = new Install())
            {
                var failure = new InvalidOperationException("Synthetic restart failure");
                var error = Throws<InvalidOperationException>(() => setup.Apply(() =>
                {
                    setup.Updated();
                    throw failure;
                }));
                Check(ReferenceEquals(error, failure), "Restart error was lost.");
                setup.Restored();
            }

            using (var setup = new Install())
            {
                Write(setup.Backup, "keep", "prior backup");
                Reject(setup);
                Content(setup.Backup, "keep", "prior backup");
                setup.Restored();
            }

            using (var setup = new Install())
            {
                string other = Path.Combine(setup.Root, "other", "backup");
                Throws<IOException>(() => UpdateFiles.Apply(setup.Root, setup.Stage, other, () => { }));
                Check(!Directory.Exists(other), "Backup escaped the update workspace.");
                string missing = Path.Combine(setup.Stage, Engine);
                File.Move(missing, missing + ".off");
                Reject(setup);
                Check(!Directory.Exists(setup.Backup), "Incomplete package entered the swap.");
                File.Move(missing + ".off", missing);
                setup.Restored();
            }

            foreach (string name in new[] { "user/settings.json", "extra.dll", "notes/other.txt" })
            {
                using var setup = new Install();
                UpdateFiles.Validate(setup.Root, setup.Stage, setup.Backup);
                Write(setup.Stage, name, "conflict");
                Reject(setup);
                Throws<IOException>(() => UpdateFiles.Validate(setup.Root, setup.Stage, setup.Backup));
                Check(!Directory.Exists(setup.Backup), "Failed preflight wrote to the installation.");
                setup.Restored();
            }

            foreach (string relative in new[] { ".", "engine/data", "docs", "ENGINE" })
            {
                using var setup = new Install();
                Environment.SetEnvironmentVariable("MSA_DATA", Path.Combine(setup.Root, relative));
                Reject(setup);
                setup.Restored();
            }

            using (var setup = new Install())
            {
                string path = Path.Combine(setup.Root, Library);
                File.SetAttributes(path, FileAttributes.ReadOnly);
                try { Reject(setup); }
                finally { File.SetAttributes(path, FileAttributes.Normal); }
                setup.Restored();
            }

            if (OperatingSystem.IsWindows())
            {
                foreach (bool installing in new[] { false, true })
                {
                    using var setup = new Install();
                    string path = installing ? Path.Combine(setup.Stage, Main) : Path.Combine(setup.Root, Library);
                    using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None)) Reject(setup);
                    setup.Restored();
                }
            }

            using (var setup = new Install())
            {
                var error = Throws<UpdateRollbackException>(() => setup.Apply(() =>
                {
                    Write(setup.Stage, Main, "unexpected file");
                    throw new IOException("Restart failed");
                }));
                Check(error.BackupDirectory == setup.Backup, "Missing recovery location.");
                Content(setup.Backup, Main, "old");
                Content(setup.Stage, Main, "unexpected file");
                Content(setup.Root, Engine, "old");
                setup.Unchanged();
            }

            CheckLinks();
        }
        finally { Environment.SetEnvironmentVariable("MSA_DATA", saved); }
    }

    private static void CheckLinks()
    {
        using var setup = new Install();
        foreach (string folder in new[] { setup.Root, setup.Stage })
        {
            string path = Path.Combine(folder, "engine", "_internal", "link");
            try { Directory.CreateSymbolicLink(path, Path.Combine(setup.Root, "user")); }
            catch (UnauthorizedAccessException) { return; }
            catch (IOException e) when ((e.HResult & 0xffff) == 1314) { return; } // No symlink privilege.
            try { Reject(setup); }
            finally { Directory.Delete(path); }
            setup.Restored();
        }
    }
}
