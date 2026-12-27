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
    public IEnumerable<Entry> Rows => Expanded ? source : highlights;
    public string ToggleText => Expanded ? "只看重点" : "全部日志";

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
                Append(highlights, entries[^1]);
            else if (e.Action == NotifyCollectionChangedAction.Remove && e.OldStartingIndex == 0)
            {
                if (highlights.Count > 0 && ReferenceEquals(e.OldItems![0], highlights[0]))
                    highlights.RemoveAt(0);
            }
            else Select(entries);
        };
    }

    private static void Append(IList<Entry> rows, Entry next)
    {
        // A single row tracks the current phase. Results replace that phase,
        // and identical consecutive messages keep the latest timestamp.
        if (rows.Count > 0 && (rows[^1].Priority == 0 ||
            rows[^1].Color == next.Color && rows[^1].Text == next.Text))
        {
            rows[^1] = next;
            return;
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
    }
}
