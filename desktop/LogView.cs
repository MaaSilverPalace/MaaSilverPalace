using System.Collections.ObjectModel;
using System.Collections.Specialized;

namespace MSA;

// Keep the displayed highlights separate from the source used for copying,
// saving and diagnostics. Live updates touch at most ten rows.
public sealed class LogView : Bindable
{
    public const int Limit = 10;
    private IReadOnlyList<Entry> source = [];
    private ObservableCollection<Entry> highlights = [];
    public bool Expanded { get; private set; }
    public bool HasEntries => source.Count > 0;
    public IEnumerable<Entry> Rows => Expanded ? source : highlights;
    public string ToggleText => Expanded ? "只看重点" : "全部日志";
    internal event Action? RowAppended;

    internal void StartRun()
    {
        highlights.Clear();
        Expanded = false;
        Changed();
    }

    internal void Toggle()
    {
        if (source.Count == 0) return;
        Expanded = !Expanded;
        Changed();
    }

    internal void Select(IReadOnlyList<Entry> entries)
    {
        source = entries;
        var rows = new List<Entry>(Limit);
        foreach (var entry in entries)
            if (entry != null) Append(rows, entry);
        highlights = new(rows);
        Expanded = false;
        Changed();
    }

    internal void Follow(ObservableCollection<Entry> entries)
    {
        Select(entries);
        entries.CollectionChanged += (_, e) =>
        {
            if (e.Action == NotifyCollectionChangedAction.Add && e.NewStartingIndex == entries.Count-1)
            {
                if (entries.Count == 1) Changed(nameof(HasEntries));
                if (Append(highlights, entries[^1]) || Expanded) RowAppended?.Invoke();
            }
            // Rolling the 200-line detail buffer must not erase the last operation
            // during a long download or fight. Clear and StartRun reset the summary.
            else if (e.Action != NotifyCollectionChangedAction.Remove || e.OldStartingIndex != 0 ||
                     entries.Count != Workspace.LiveLogLimit)
                Select(entries);
        };
    }

    private static bool Append(IList<Entry> rows, Entry next)
    {
        if (next.Priority == 0)
        {
            var text = next.Highlight ?? next.Text;
            if (IsTrace(text)) return false;
            if (text != next.Text) next = next with { Text = text };
        }
        // Different actions often share the same info color, even within one second.
        if (rows.Count > 0 && rows[^1].Color == next.Color && rows[^1].Text == next.Text)
        {
            rows[^1] = next;
            return true;
        }
        if (rows.Count == Limit)
        {
            // Always keep the latest steps. Among older entries, prefer
            // failures, then warnings, then successful task results.
            int remove = 0;
            for (int i = 1; i < Limit - 2; i++)
                if (rows[i].Priority < rows[remove].Priority) remove = i;
            rows.RemoveAt(remove);
        }
        rows.Add(next);
        return true;
    }

    // Plain worker logs (and older saved runs) mix actions with per-frame diagnostics.
    private static readonly string[] TracePrefixes =
    [
        "图像识别 · ", "识别画面 · ", "已点击关闭", "已按 Esc ", "菜单已打开，等待识别",
        "已核实目录移动 ", "奖励标记 (", "周奖励光球 (", "未见奖励标记 · 原地转动",
        "本局已发送普攻 ", "普攻短按 ", "已识别新上场角色 · ", "战斗角色 · ",
        "战斗优先级 · ", "角色识别 · ", "角色适配 · 按当前角色", "实战普攻 · 仅短按",
        "火候控制 · ", "PC 火候控制 · ", "牛奶打发 · ", "PC 牛奶打发 · ",
        "正在靠近咖啡工坊 · 第 "
    ];

    private static bool IsTrace(string text)
    {
        if (string.IsNullOrWhiteSpace(text) || text is "已点击菜单" or "已点击显示 PC 开始提示") return true;
        foreach (var prefix in TracePrefixes)
            if (text.StartsWith(prefix, StringComparison.Ordinal)) return true;
        return text.Contains(" · 已发送", StringComparison.Ordinal)
            || text.Contains(" · 已击败 ", StringComparison.Ordinal)
            || text.Contains(" · 已等待 ", StringComparison.Ordinal)
            || text.Contains(" · 持续 ", StringComparison.Ordinal)
            || text.StartsWith("已提交第 ", StringComparison.Ordinal) && text.Contains(" 单 · ", StringComparison.Ordinal);
    }
}
