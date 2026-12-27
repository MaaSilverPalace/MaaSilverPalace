using System.Buffers.Binary;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using MSA;

internal static class DiagnosticsChecks
{
    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException("Diagnostics: " + message);
    }

    private static byte[] Text(string value) => Encoding.UTF8.GetBytes(value);

    public static void Run()
    {
        string parent = Path.GetFullPath(Path.Combine(".local", "layout"));
        Directory.CreateDirectory(parent);
        string root = Path.Combine(parent, "diagnostics-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            PrivacyAndBundle(root);
            Quota(root);
            PrivacyPrimitives(root);
            DesktopQueue();
            Console.WriteLine("Diagnostics · sanitized bundle, allowlists, corrupt tails, quotas passed.");
        }
        finally
        {
            try { Directory.Delete(root, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }

    private static void PrivacyAndBundle(string root)
    {
        string parent = Path.GetDirectoryName(root)!;
        const string user = @"C:\Users\TestUserName";
        const string secret = "secret-123456";
        Directory.CreateDirectory(Path.Combine(root, "logs"));
        Directory.CreateDirectory(Path.Combine(root, "templates"));
        var raw = new Dictionary<string, byte[]>
        {
            ["logs/desktop.log"] = Text($"2026-12-23T10:00:00+08:00 [INFO] path {user}\\Documents\\x.txt\r\n2026-12-23T10:00:01+08:00 [ERROR] cdk: \"{secret}\"\r\n"),
            ["logs/desktop.log.1"] = Text($"old path {user.Replace('\\', '/')}/AppData token={secret}\r\n"),
            ["logs/engine.log"] = Text($"Traceback: File \"{user}\\source\\a.py\", line 9\r\nRuntimeError: failed\r\n"),
            ["logs/engine.log.1"] = Text("previous engine log with cdk=" + secret + "\n"),
            ["templates/bag.json"] = Text("[1,2,3,4,5,6]"),
            ["settings.json"] = Text(
                "{\"AutoLaunch\":true,\"TimeoutIndex\":2,\"Selected\":[\"enter\",\"mail\"],\"TaskOrder\":[\"mail\",\"enter\"]," +
                "\"Timing\":{\"page_seconds\":12,\"poll_ms\":650,\"post_tap_ms\":700}," +
                "\"Options\":{\"claim_mail\":true,\"claim_sign\":true,\"events\":[\"fortnight\"],\"claim_estate\":true}," +
                "\"Practice\":{\"presses\":8,\"hold_ms\":100,\"interval_ms\":500,\"mode\":\"skills\",\"seconds\":120,\"reward\":\"auto\",\"reserve\":40,\"burst_ms\":650,\"rounds\":4,\"tier\":1,\"cap\":0,\"refill\":true,\"refill_limit\":2}," +
                $"\"cdk\":\"{secret}\",\"token\":\"secret-token-xyz\",\"secret\":\"{secret}\"," +
                $"\"selected_record_instance\":\"{user.Replace("\\", "\\\\")}\\\\instances\\\\private\"}}"),
            ["startup.json"] = Text(
                "{\"Platform\":0,\"Trigger\":0,\"Timeout\":150," +
                $"\"ConsolePath\":\"{user.Replace("\\", "\\\\")}\\\\MuMuManager.exe\"," +
                $"\"Launcher\":\"{user.Replace("\\", "\\\\")}\\\\Launcher.exe\"}}")
        };
        byte[] tinyPng = new byte[24];
        new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }.CopyTo(tinyPng, 0);
        BinaryPrimitives.WriteUInt32BigEndian(tinyPng.AsSpan(16), 36);
        BinaryPrimitives.WriteUInt32BigEndian(tinyPng.AsSpan(20), 22);
        raw["templates/bag.png"] = [.. tinyPng, .. Text("UNIQUE_IMAGE_BYTES_DO_NOT_EXPORT")];
        raw["templates/menu.png"] = [.. tinyPng, .. Text("UNIQUE_IMAGE_BYTES_DO_NOT_EXPORT")];

        var records = new List<Record>();
        for (int i = 0; i < 12; i++)
        {
            records.Add(new Record(
                $"2026-12-{10 + i:D2}  09:00:00", "PRIVATE_DEVICE_NAME", "已完成", "00:42",
                [new StepResult("mail", "邮件奖励", "已完成", $"detail {user}\\a mail token={secret}", "done", DateTime.Now)],
                [new Entry("09:00:01", $"path {user}\\Documents\\result.txt cdk: \"{secret}\"", "#667993")],
                "PRIVATE_SERIAL_XYZ", null, "运行队列", null, $@"{user}\instances\private", ["private-action-id"]));
        }
        raw["history.json"] = JsonSerializer.SerializeToUtf8Bytes(records);
        using (var output = new StringWriter())
        {
            for (int i = 0; i < 105; i++)
            {
                var action = new Dictionary<string, object?>
                {
                    ["at"] = $"2026-12-23T10:{i / 60:D2}:{i % 60:D2}", ["kind"] = i % 2 == 0 ? "battle" : "gift",
                    ["state"] = "verified", ["serial"] = "PRIVATE_SERIAL_XYZ", ["message"] = "PRIVATE_MESSAGE " + secret,
                    ["before"] = new Dictionary<string, object?> { ["have"] = 120 - i, ["person"] = "PRIVATE_PERSON", ["nested"] = new { x = i } },
                    ["after"] = new Dictionary<string, object?> { ["have"] = 110 - i, ["score"] = 10.5, ["token"] = secret },
                    ["options"] = new { recipient = "PRIVATE_PERSON" }
                };
                output.WriteLine(JsonSerializer.Serialize(action));
                if (i == 30) output.WriteLine("not json secret-123456");
            }
            output.Write("{\"at\":\"torn\",\"token\":\"secret-123456\"");
            raw["actions.jsonl"] = Text(output.ToString());
        }
        using (var output = new StringWriter())
        {
            for (int i = 0; i < 205; i++)
            {
                var row = new Dictionary<string, object?>
                {
                    ["at"] = $"2026-12-23T10:{i / 60:D2}:{i % 60:D2}", ["session"] = "PRIVATE_SESSION", ["serial"] = "PRIVATE_SERIAL_XYZ",
                    ["source"] = "日常任务", ["event"] = "进入", ["seconds"] = i, ["key"] = "home", ["mode"] = "ready",
                    ["label"] = "主城 · " + $"进度{i}", ["progress"] = "1/3", ["amount"] = "精力 123", ["speed"] = "—",
                    ["reason"] = $"from {user}\\reason cdk={secret}", ["unknown"] = "PRIVATE_EXTRA"
                };
                output.WriteLine(JsonSerializer.Serialize(row));
            }
            output.Write("{\"at\":\"torn\",\"token\":\"secret-123456\"");
            raw["observations.jsonl"] = Text(output.ToString());
        }
        foreach (var file in raw)
        {
            string path = Path.Combine(root, file.Key);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllBytes(path, file.Value);
        }
        byte[] beforeZipBytes = raw["templates/bag.png"];
        var environment = new DiagnosticEnvironment(
            "0.2.3", "Windows Test", ".NET 10", "pc", "PC 国服", "1920 × 1080", "DirectML 快速模式",
            $"failure at {user}\\private.txt token={secret}");
        var now = new DateTimeOffset(2026, 12, 23, 23, 30, 0, TimeSpan.FromHours(8));
        byte[] zip = DiagnosticBundle.Build(root, environment, records, null, records[11], now);

        foreach (var file in raw)
        {
            string path = Path.Combine(root, file.Key);
            Require(File.ReadAllBytes(path).AsSpan().SequenceEqual(file.Value), "export changed source " + file.Key);
        }
        var entries = new Dictionary<string, byte[]>();
        using (var archive = new ZipArchive(new MemoryStream(zip), ZipArchiveMode.Read))
        {
            int total = 0;
            foreach (var entry in archive.Entries)
            {
                Require(entries.TryAdd(entry.FullName, []), "duplicate archive entry " + entry.FullName);
                Require(!entry.FullName.StartsWith('/') && !entry.FullName.Contains(".."), "unsafe archive path");
                using var stream = entry.Open();
                using var memory = new MemoryStream();
                stream.CopyTo(memory);
                byte[] data = memory.ToArray();
                entries[entry.FullName] = data;
                total += data.Length;
                Require(data.Length <= DiagnosticBundle.MaxSourceBytes, "entry exceeds 1 MiB " + entry.FullName);
            }
            Require(total <= DiagnosticBundle.MaxUncompressedBytes, "archive raw total exceeds 12 MiB");
        }
        string[] expected =
        [
            "summary.json", "logs/desktop.log", "logs/desktop.log.1", "logs/engine.log", "logs/engine.log.1",
            "recent-history.json", "recent-actions.jsonl", "recent-observations.jsonl", "settings-sanitized.json"
        ];
        Require(entries.Keys.Order().SequenceEqual(expected.Order()), "unexpected archive entries: " + string.Join(", ", entries.Keys));
        Require(!entries.Keys.Any(name => name.EndsWith(".png", StringComparison.OrdinalIgnoreCase) ||
            name.EndsWith(".jpg", StringComparison.OrdinalIgnoreCase)), "image entry exported");
        string[] forbidden = ["TestUserName", secret, "secret-token-xyz", "PRIVATE_DEVICE_NAME", "PRIVATE_SERIAL_XYZ",
            "PRIVATE_MESSAGE", "PRIVATE_PERSON", "PRIVATE_SESSION", "PRIVATE_EXTRA", "UNIQUE_IMAGE_BYTES_DO_NOT_EXPORT",
            "private-action-id", "PRIVATE_PARTIAL"];
        foreach (var pair in entries)
        {
            foreach (string marker in forbidden)
            {
                Require(!Encoding.UTF8.GetString(pair.Value).Contains(marker, StringComparison.Ordinal),
                    $"sensitive marker {marker} in {pair.Key}");
                Require(!pair.Key.Contains(marker), "sensitive filename " + pair.Key);
            }
        }
        using var summaryJson = JsonDocument.Parse(entries["summary.json"]);
        var summary = summaryJson.RootElement;
        Require(summary.GetProperty("directml_status").GetString() == "DirectML 快速模式", "environment summary missing");
        Require(summary.GetProperty("last_error_summary").GetString()!.Contains("<USER>", StringComparison.Ordinal), "summary error not redacted");
        var bag = summary.GetProperty("templates").EnumerateArray().Single(item =>
            item.GetProperty("platform").GetString() == "android" && item.GetProperty("icon").GetString() == "bag");
        Require(bag.GetProperty("source").GetString() == "user" && bag.GetProperty("width").GetInt32() == 36 &&
            bag.GetProperty("height").GetInt32() == 22, "user template dimensions");
        var pcBag = summary.GetProperty("templates").EnumerateArray().Single(item =>
            item.GetProperty("platform").GetString() == "pc" && item.GetProperty("icon").GetString() == "bag");
        Require(pcBag.GetProperty("source").GetString() == "missing", "pc template status");

        using (var history = JsonDocument.Parse(entries["recent-history.json"]))
        {
            Require(history.RootElement.GetArrayLength() == 11, "history must be recent ten plus selected");
            Require(history.RootElement.EnumerateArray().Count(row => row.GetProperty("selected").GetBoolean()) == 1, "selected record marker");
            Require(history.RootElement[10].GetProperty("date").GetString()!.StartsWith("2026-12-21"), "older selected record omitted");
            Require(history.RootElement[0].TryGetProperty("serial", out _) == false, "history serial exported");
        }
        string[] actions = Encoding.UTF8.GetString(entries["recent-actions.jsonl"]).Split('\n', StringSplitOptions.RemoveEmptyEntries);
        Require(actions.Length == 100, "actions must keep the latest 100 valid records");
        using (var action = JsonDocument.Parse(actions[^1]))
        {
            Require(action.RootElement.GetProperty("before").GetProperty("have").GetInt32() == 16, "action numeric change lost");
            Require(action.RootElement.GetProperty("before").TryGetProperty("person", out _) == false, "action string leaked");
            Require(action.RootElement.GetProperty("after").GetProperty("score").GetDouble() == 10.5, "action float lost");
        }
        string[] observations = Encoding.UTF8.GetString(entries["recent-observations.jsonl"]).Split('\n', StringSplitOptions.RemoveEmptyEntries);
        Require(observations.Length == 200, "observations must keep the latest 200 valid records");
        using (var observation = JsonDocument.Parse(observations[^1]))
            Require(observation.RootElement.GetProperty("label").GetString() == "主城 · 进度204", "observation allowlist");
        using var settings = JsonDocument.Parse(entries["settings-sanitized.json"]);
        Require(settings.RootElement.GetProperty("auto_launch").GetBoolean(), "settings snapshot");
        Require(settings.RootElement.GetProperty("practice").GetProperty("reserve").GetInt32() == 40, "practice snapshot");
        Require(settings.RootElement.GetProperty("practice").GetProperty("refill_limit").GetInt32() == 2, "refill snapshot");
        Require(settings.RootElement.GetProperty("startup").GetProperty("emulator_executable").GetString() == "MuMuManager.exe", "path must be basename");
        Require(settings.RootElement.GetProperty("task_order").EnumerateArray().Select(item => item.GetString()).SequenceEqual(["mail", "enter"]), "order whitelist");

        DiagnosticPreferences live = new()
        {
            TaskOrder = ["enter", "invented"], SelectedQueue = ["mail", "resources"], Events = ["opening", "secret"],
            PracticeMode = "adaptive", DailyMode = "adaptive", Reward = "double", EmulatorExecutable = $@"{user}\MuMuPlayer.exe",
            LauncherExecutable = $@"{user}\Launcher.exe"
        };
        byte[] customZip = DiagnosticBundle.Build(root, environment, records, live, null, now);
        using (var custom = JsonDocument.Parse(ReadEntry(customZip, "settings-sanitized.json")))
        {
            Require(custom.RootElement.GetProperty("task_order").GetArrayLength() == 1 &&
                custom.RootElement.GetProperty("selected_queue")[0].GetString() == "mail" &&
                custom.RootElement.GetProperty("selected_queue")[1].GetString() == "resources", "live preferences not allowlisted");
            Require(custom.RootElement.GetProperty("startup").GetProperty("emulator_executable").GetString() == "MuMuPlayer.exe", "filename extraction");
            Require(custom.RootElement.GetProperty("practice").GetProperty("mode").GetString() == "adaptive" &&
                custom.RootElement.GetProperty("daily").GetProperty("mode").GetString() == "adaptive", "adaptive mode lost in diagnostics");
            Require(!custom.RootElement.GetRawText().Contains("secret", StringComparison.OrdinalIgnoreCase), "unknown enum emitted");
        }

        string url = DiagnosticBundle.FeedbackUrl(environment, root);
        string decoded = Uri.UnescapeDataString(url);
        Require(url.StartsWith("https://github.com/MaaSilverPalace/MaaSilverPalace/issues/new?", StringComparison.Ordinal), "feedback URL");
        Require(!decoded.Contains("TestUserName", StringComparison.Ordinal) && !decoded.Contains(secret, StringComparison.Ordinal), "feedback leaked error");
        Require(decoded.Contains("请将刚生成的", StringComparison.Ordinal) && decoded.Contains("0.2.3", StringComparison.Ordinal), "feedback template missing");
        string copied = DiagnosticBundle.FormatRunLog(records[0], root);
        Require(copied.Contains("<USER>", StringComparison.Ordinal) && !copied.Contains("TestUserName", StringComparison.Ordinal) &&
            !copied.Contains(secret, StringComparison.Ordinal), "clipboard log not redacted");

        string destination = Path.Combine(parent, "diagnostic-save-" + Guid.NewGuid().ToString("N") + ".zip");
        try
        {
            DiagnosticBundle.SaveAtomically(destination, zip);
            Require(File.ReadAllBytes(destination).AsSpan().SequenceEqual(zip), "atomic save content");
            Require(!Directory.GetFiles(parent, "." + Path.GetFileName(destination) + ".*").Any(), "temp archive left behind");
        }
        finally { if (File.Exists(destination)) File.Delete(destination); }
    }

    private static byte[] ReadEntry(byte[] zip, string name)
    {
        using var archive = new ZipArchive(new MemoryStream(zip), ZipArchiveMode.Read);
        using var stream = archive.GetEntry(name)!.Open();
        using var memory = new MemoryStream();
        stream.CopyTo(memory);
        return memory.ToArray();
    }

    private static void Quota(string root)
    {
        string logs = Path.Combine(root, "quota");
        string chunk = new('x', 600 * 1024);
        foreach (string marker in new[] { "FIRST_RECORD", "SECOND_RECORD", "THIRD_RECORD" })
            Require(DiagnosticLogFile.Append(logs, "desktop.log", marker + chunk), "append/rotation should succeed");
        string current = Path.Combine(logs, "logs", "desktop.log"), old = current + ".1";
        Require(Directory.GetFiles(Path.Combine(logs, "logs")).Select(Path.GetFileName).Order().SequenceEqual(["desktop.log", "desktop.log.1"]), "two log files");
        Require(new FileInfo(current).Length <= DiagnosticLogFile.MaxFileBytes && new FileInfo(old).Length <= DiagnosticLogFile.MaxFileBytes, "hard file cap");
        Require(File.ReadAllText(current).Contains("THIRD_RECORD") && File.ReadAllText(old).Contains("SECOND_RECORD") &&
            !File.ReadAllText(old).Contains("FIRST_RECORD"), "rotation keeps newest pair");

        string unicodeRoot = Path.Combine(root, "unicode");
        Require(DiagnosticLogFile.Append(unicodeRoot, "desktop.log", DiagnosticLogFile.FormatRecord("INFO", "HEAD" + new string('记', 2000) + "TAIL"), 1024), "oversized record");
        byte[] raw = File.ReadAllBytes(Path.Combine(unicodeRoot, "logs", "desktop.log"));
        Require(raw.Length <= 1024 && raw.AsSpan().SequenceEqual(Encoding.UTF8.GetBytes(Encoding.UTF8.GetString(raw))), "UTF-8 clamp");
        string text = Encoding.UTF8.GetString(raw);
        Require(text.Contains("HEAD") && text.Contains("TAIL") && text.Contains("已截断"), "oversize keeps head, tail and marker");

        string heldRoot = Path.Combine(root, "held");
        Require(DiagnosticLogFile.Append(heldRoot, "desktop.log", "BASE_RECORD" + chunk), "initial lock fixture");
        string heldFile = Path.Combine(heldRoot, "logs", "desktop.log");
        long originalLength = new FileInfo(heldFile).Length;
        using (var reader = new FileStream(heldFile, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            Require(!DiagnosticLogFile.Append(heldRoot, "desktop.log", "MUST_NOT_APPEND" + chunk), "full log grew while rotation was blocked");
            Require(new FileInfo(heldFile).Length == originalLength && !File.ReadAllText(heldFile).Contains("MUST_NOT_APPEND"), "quota failed under reader lock");
        }
        Require(DiagnosticLogFile.Append(heldRoot, "desktop.log", "RECOVERED_RECORD" + chunk), "rotation did not recover");
        Require(File.ReadAllText(heldFile).Contains("RECOVERED_RECORD") && new FileInfo(heldFile).Length <= DiagnosticLogFile.MaxFileBytes, "recovered append");

        string legacyRoot = Path.Combine(root, "legacy");
        Directory.CreateDirectory(Path.Combine(legacyRoot, "logs"));
        File.WriteAllText(Path.Combine(legacyRoot, "logs", "desktop.log"), new string('L', 2 * DiagnosticLogFile.MaxFileBytes + 17));
        Require(DiagnosticLogFile.Append(legacyRoot, "desktop.log", "NEW_RECORD"), "legacy rotation");
        Require(new FileInfo(Path.Combine(legacyRoot, "logs", "desktop.log")).Length <= DiagnosticLogFile.MaxFileBytes &&
            new FileInfo(Path.Combine(legacyRoot, "logs", "desktop.log.1")).Length <= DiagnosticLogFile.MaxFileBytes &&
            File.ReadAllText(Path.Combine(legacyRoot, "logs", "desktop.log")).Contains("NEW_RECORD"), "legacy history broke quota");
    }

    private static void PrivacyPrimitives(string root)
    {
        const string user = @"C:\Users\TestUserName";
        const string secret = "secret-123456";
        string sample = $"{user}\\file.dll {user.Replace('\\', '/')}/file.dll " +
                        $"{user.Replace("\\", "\\\\")}\\\\file.dll cdk: \"{secret}\" token=abc123 Authorization: Bearer abcdefghijk";
        string clean = DiagnosticPrivacy.Redact(sample, root);
        Require(!clean.Contains("TestUserName", StringComparison.Ordinal) && !clean.Contains(secret, StringComparison.Ordinal) &&
            !clean.Contains("abc123", StringComparison.Ordinal) && !clean.Contains("abcdefghijk", StringComparison.Ordinal), "redaction variants");
        Require(clean.Contains("<USER>", StringComparison.Ordinal) && clean.Contains("<REDACTED>", StringComparison.Ordinal), "redaction markers");
        Require(DiagnosticPrivacy.Redact(clean, root) == clean, "redaction must be idempotent");
        foreach (var folder in new[] {root, Path.Combine(root, "second"), root})
        {
            var file = Path.Combine(folder, "sample.txt");
            Require(DiagnosticPrivacy.Redact(file, folder) == @"<DATA>\sample.txt",
                "cached redaction rules must follow the requested data folder");
        }
        Require(DiagnosticPrivacy.ClampUtf8("a记b", 3) == "a", "UTF-8 prefix boundary");
        Require(DiagnosticPrivacy.ClampUtf8("a记b", 4, true) == "记b", "UTF-8 tail boundary");
        Require(DiagnosticPrivacy.ClampUtf8("a记b", 2, true) == "b", "UTF-8 tail drops a partial character");
        Require(DiagnosticBundle.SuggestedFileName(new DateTimeOffset(2026, 12, 23, 23, 30, 5, TimeSpan.FromHours(8))) ==
            "MaaSilverPalace-诊断包-20261223-233005.zip", "diagnostic filename");
    }

    private static void DesktopQueue()
    {
        DiagnosticLog.Write("DIAGNOSTIC_ASYNC_MARKER token=secret-async-123456", "warning");
        DiagnosticLog.FlushPending();
        string path = Path.Combine(Worker.UserFolder, "logs", "desktop.log");
        string text = "";
        for (int attempt = 0; attempt < 100; attempt++)
        {
            if (File.Exists(path))
            {
                using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                using var reader = new StreamReader(stream, Encoding.UTF8);
                text = reader.ReadToEnd();
                if (text.Contains("DIAGNOSTIC_ASYNC_MARKER", StringComparison.Ordinal)) break;
            }
            Thread.Sleep(10);
        }
        Require(text.Contains("DIAGNOSTIC_ASYNC_MARKER", StringComparison.Ordinal), "desktop background queue did not persist");
        Require(!text.Contains("secret-async-123456", StringComparison.Ordinal) && text.Contains("<REDACTED>", StringComparison.Ordinal),
            "desktop background queue stored an unredacted credential");
    }

    public static void RunUi(Window window, Grid frame, Workspace vm, Action<string, int, int> save)
    {
        T Named<T>(string name) where T : DependencyObject => (T)window.FindName(name);
        var history = Named<RadioButton>("HistoryNav");
        var records = Named<ListBox>("RunHistory");
        var copy = Named<Button>("CopyRunLogButton");
        var export = Named<Button>("ExportDiagnosticsButton");
        var settingsExport = Named<Button>("SettingsExportDiagnosticsButton");
        var feedback = Named<Button>("FeedbackButton");
        var tools = Named<Border>("DiagnosticTools");
        var preferences = Named<ScrollViewer>("PreferencesScroll");
        window.Dispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.ApplicationIdle);

        vm.Records.Insert(0, new Record("2026-12-23  23:30:00", vm.DeviceName, "已完成", "00:08",
            [new StepResult("mail", "邮件奖励", "已完成", "没有待领取附件", "done", DateTime.Now)],
            [new Entry("23:30:01", "邮件奖励 · 没有待领取附件", "#228465")], vm.DeviceAddress, Source: "诊断布局检查"));
        Named<RadioButton>("HomeNav").IsChecked = true;
        history.IsChecked = true;
        records.SelectedIndex = 0;
        window.Dispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
        Require(copy.IsEnabled && export.IsEnabled, "history actions should be enabled for a run with logs");
        foreach (var width in new[] { 874, 1000 })
        {
            int height = width == 874 ? 523 : 597;
            save($"diagnostics-records-{width}", width, height);
            CheckInside(window, frame, copy, width, height); CheckInside(window, frame, export, width, height);
        }
        records.SelectedItem = null;
        window.Dispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
        Require(!copy.IsEnabled && export.IsEnabled, "copy must disable without selection while global export stays available");

        Named<RadioButton>("DeviceNav").IsChecked = true;
        Named<RadioButton>("AutomationTab").IsChecked = true;
        preferences.ScrollToTop();
        window.Dispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
        Require(tools.Visibility == Visibility.Visible && settingsExport.IsEnabled && feedback.IsEnabled &&
            settingsExport.ActualWidth > 0 && feedback.ActualWidth > 0, "settings diagnostics actions hidden or disabled");
        foreach (var width in new[] { 874, 1000 })
        {
            int height = width == 874 ? 523 : 597;
            save($"diagnostics-settings-{width}", width, height);
            CheckInside(window, frame, settingsExport, width, height); CheckInside(window, frame, feedback, width, height);
            var first = settingsExport.TranslatePoint(new Point(0, 0), frame);
            var second = feedback.TranslatePoint(new Point(0, 0), frame);
            Require(first.X + settingsExport.ActualWidth <= second.X + 0.5 || second.X + feedback.ActualWidth <= first.X + 0.5, "diagnostic buttons overlap");
        }
        vm.Records.RemoveAt(0);
        window.Dispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
    }

    private static void CheckInside(Window window, Grid frame, FrameworkElement element, int width, int height)
    {
        Require(element.Visibility == Visibility.Visible, "element not visible " + element.Name);
        var topLeft = element.TranslatePoint(new Point(0, 0), frame);
        var bottomRight = element.TranslatePoint(new Point(element.ActualWidth, element.ActualHeight), frame);
        Require(element.ActualWidth > 0 && element.ActualHeight > 0 && topLeft.X >= -0.5 && topLeft.Y >= -0.5 &&
            bottomRight.X <= width + 0.5 && bottomRight.Y <= height + 0.5,
            $"{element.Name} overflows {width} × {height}: {topLeft} → {bottomRight}");
    }
}
