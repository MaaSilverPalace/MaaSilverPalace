using System.Text.Json.Serialization;

namespace MSA;

public sealed record MaterialSource(string Kind, string Name, string Category, string Material, int? Cost, string Weekly)
{
    [JsonIgnore] public bool IsStage => Kind == "stage" && Cost is > 0 and <= 240;
    [JsonIgnore] public string Price => Cost?.ToString() ?? (Kind == "world" ? "—" : "待核对");
    [JsonIgnore] public string Accent => Kind switch { "world" => "#257765", "weekly" => "#A76819", _ => "#365F88" };
    [JsonIgnore] public string Tint => Kind switch { "world" => "#E6F5F0", "weekly" => "#FCF1DD", _ => "#EBF2FA" };
    [JsonIgnore] public string Symbol => Kind switch { "world" => "\uE707", "weekly" => "\uE787", _ => "\uE8A9" };
}

public sealed record GrowthSnapshot(string Serial, string At, string Name, string Energy, MaterialSource[] Sources)
{
    [JsonIgnore] public bool Valid => !string.IsNullOrWhiteSpace(Serial) && !string.IsNullOrWhiteSpace(Name)
        && DateTime.TryParse(At, out _) && Sources is { Length: > 0 and <= 60 }
        && Sources.All(s => s is { Kind: "stage" or "world" or "weekly" } && !string.IsNullOrWhiteSpace(s.Name))
        && Sources.Select(s => s.Name).Distinct().Count() == Sources.Length;
}

public sealed partial class Workspace
{
    private const string GrowthFile = "growth.json";
    private Dictionary<string,GrowthSnapshot> goalsByDevice = [];
    private string filterBy = "all";
    private string readingNote = "";
    private string noteSerial = "";
    public bool ReadingGrowth { get; set; }
    public bool CanReadGrowth => Online && GameVersion != "未安装" && Idle;
    public string GrowthButton => ReadingGrowth ? "正在读取…" : "读取培养目标";
    public GrowthSnapshot? Target => Online ? goalsByDevice.GetValueOrDefault(DeviceAddress) : null;
    public bool HasTarget => Target != null;
    public string TargetName => Target?.Name ?? "尚未读取";
    public string TargetTime => Target is { } snapshot ? $"读取于 {ShortTime(snapshot.At)}" : "先在游戏中选择角色";
    public string Weekly => Target?.Sources.FirstOrDefault(s => s.Kind == "weekly")?.Weekly is { Length: > 0 } quota ? quota : "—";
    public string WeeklyHint => Target?.Sources.FirstOrDefault(s => s.Kind == "weekly") is { } row ?
        $"{row.Name} · 读取时的剩余收取奖励次数" : "清单中未识别到每周奖励次数";
    public string GrowthFilter
    {
        get => filterBy;
        set { filterBy = value; Changed(nameof(SourceRows)); Changed(nameof(GrowthEmpty)); }
    }
    public MaterialSource[] SourceRows
    {
        get
        {
            if (cachedFilter != GrowthFilter || cachedTarget != Target)
            {
                cachedTarget = Target;
                cachedFilter = GrowthFilter;
                cachedRows = Target?.Sources.Where(s => filterBy == "all" || s.Kind == filterBy).ToArray() ?? [];
            }
            return cachedRows;
        }
    }
    private string cachedFilter = "";
    private GrowthSnapshot? cachedTarget;
    private MaterialSource[] cachedRows = [];
    public string GrowthEmpty => SourceRows.Length != 0 ? "" :
        !Online ? (IsPc ? "连接 PC 国服后可读取培养目标" : "连接安卓设备后可读取培养目标") :
        Target == null ? "在游戏中打开「待办事项 → 历练 → 培养目标」，再点右上角读取" : "本次清单没有此类来源";
    public string GrowthNote => !ReadingGrowth && GoalChanged ? $"当前角色是{CurrentTarget}，请重新读取培养目标" :
        noteSerial == DeviceAddress && readingNote.Length > 0 ? readingNote :
        Target != null ? $"共 {Target.Sources.Length} 个来源 · {Target.Sources.Count(s => s.IsStage)} 个常规副本可加入计划" :
        "只滚动培养清单，不点击前往或更换目标";
    public void NoteGrowth(string value)
    {
        noteSerial = DeviceAddress;
        readingNote = value;
        Changed(nameof(GrowthNote));
    }

    private readonly Dictionary<string, string> seenGoals = [];
    public void ObserveTarget(string label)
    {
        const string prefix = "培养目标 · ";
        if (!Online || !label.StartsWith(prefix, StringComparison.Ordinal) || label.Length <= prefix.Length) return;
        var target = label[prefix.Length..];
        if (CurrentTarget == target) return;
        seenGoals[DeviceAddress] = target;
        Changed(nameof(CurrentTarget));
        Changed(nameof(CanPlanGoal));
        Changed(nameof(GrowthNote));
        Changed(nameof(GrowthTile));
        Changed(nameof(GrowthTileTitle));
        Changed(nameof(GrowthTileUnit));
        Changed(nameof(GrowthTileHint));
    }
    public string CurrentTarget => Online ? seenGoals.GetValueOrDefault(DeviceAddress, "") : "";
    private bool GoalChanged => Target != null && CurrentTarget.Length > 0 && CurrentTarget != Target.Name;
    public bool CanPlanGoal => Idle && !GoalChanged;
    public string GrowthTile => CurrentTarget.Length > 0 ? CurrentTarget : HasTarget ? TargetName : StageCount;
    public string GrowthTileTitle => CurrentTarget.Length > 0 || HasTarget ? "培养目标" : "已识别副本";
    public string GrowthTileUnit => CurrentTarget.Length > 0 || HasTarget ? "" : StageUnit;
    public string GrowthTileHint => CurrentTarget.Length > 0 || HasTarget ? "查看培养来源和每周奖励次数" : ScanDate;

    private void LoadGrowth()
    {
        try
        {
            var snapshots = LocalStore.Load<Dictionary<string,GrowthSnapshot>>(GrowthFile);
            if (snapshots != null)
                goalsByDevice = snapshots.Where(p => p.Value is { Valid: true } && p.Key == p.Value.Serial)
                    .ToDictionary(p => p.Key, p => p.Value);
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            Log("无法读取上次培养清单", "warning");
        }
    }

    public bool SetGrowth(GrowthSnapshot? result)
    {
        if (!Online || result is not { Valid: true } || result.Serial != DeviceAddress ||
            (CurrentTarget.Length > 0 && CurrentTarget != result.Name)) return false;
        goalsByDevice[DeviceAddress] = result;
        NoteGrowth("");
        try { LocalStore.Save(GrowthFile, goalsByDevice); }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            NoteGrowth("已读取，未能保存到本机");
            Log(GrowthNote, "warning");
        }
        Changed();
        return true;
    }

    public void AddMaterial(MaterialSource source)
    {
        if (!CanPlanGoal || !source.IsStage || Target?.Sources.Contains(source) != true ||
            !ReferenceStages.Any(g => g.Category == source.Category)) return;
        IncludeStage(source.Category, source.Name);
        NoteGrowth(PlanFeedback);
    }
    public void AddMaterialToFarm(MaterialSource source)
    {
        if (!CanPlanGoal || !source.IsStage || Target?.Sources.Contains(source) != true) return;
        var matched = ReferenceStages.FirstOrDefault(g => g.Category == source.Category && g.Name == source.Name);
        if (matched == null) { AddMaterial(source); return; }
        if (AddStageToFarm(matched)) NoteGrowth(PlanFeedback);
        else NoteGrowth("未能添加副本，请检查刷本计划和局数上限");
    }

    // A later directory scan supersedes a goal list. World and weekly links
    // never count as ordinary repeatable stages, even if they have a cost.
    private bool NewerGoal => Target is { } t &&
        (CurrentScan == null || string.CompareOrdinal(t.At, CurrentScan.At) > 0);

    private StageInfo[] BudgetStages(Catalogue? scan)
    {
        var cards = scan?.Items ?? ReferenceStages;
        if (!NewerGoal) return cards;
        var available = cards.ToList();
        foreach (var source in Target!.Sources.Where(s => s.IsStage))
        {
            var i = available.FindIndex(c => c.Name == source.Name && c.Category == source.Category);
            if (i < 0) available.Add(new(source.Category, source.Name, source.Material, source.Cost, "前往"));
            else if (available[i].Cost != source.Cost)
                available[i] = available[i] with { Cost = null, Entry = "待确认" };
        }
        return available.ToArray();
    }
}
