using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace MSA;

public sealed record StageGoal(string Category, string Name, int Count);
public sealed record DungeonPlan(int Reserve, int Limit, StageGoal[] Goals)
{
    public static readonly DungeonPlan Empty = new(0, 0, []);
    [JsonIgnore]
    public bool Valid => Reserve is >= 0 and <= 240 && Reserve % 10 == 0 &&
        Limit is >= 0 and <= 240 && Limit % 10 == 0 && Goals is { Length: <= 100 } &&
        Goals.All(g => g is { Count: >= 1 and <= 99 } &&
            !string.IsNullOrWhiteSpace(g.Category) && !string.IsNullOrWhiteSpace(g.Name)) &&
        Goals.DistinctBy(g => (g.Category, g.Name)).Count() == Goals.Length;

    public Allocation Estimate(StageInfo[] stages, int? energy)
    {
        // A missing or ambiguous card is never a free run.
        int? budget = energy.HasValue ? Math.Min(Math.Max(0, energy.Value - Reserve),
            Limit == 0 ? int.MaxValue : Limit) : null;
        int spent = 0;
        List<PlanLine> lines = [];
        foreach (var goal in Goals)
        {
            var hits = stages.Where(s => s.Name == goal.Name && s.Category == goal.Category).ToArray();
            var card = hits.Length == 1 ? hits[0] : null;
            int? price = card is { Cost: > 0, Entry: "前往" or "一阶" or "参考" } ? card.Cost : null;
            int? funded = price is int unit && budget is int available
                ? Math.Min(goal.Count, (available - spent) / unit) : null;
            var reason = price == null ?
                card?.Entry is "未解锁" or "未开放" or "暂未开放" ? card.Entry : "待核对" :
                funded == null ? "精力未知" : funded < goal.Count ? "预算不足" : "可安排";
            lines.Add(new(goal, price, funded, reason, lines.Count > 0, lines.Count + 1 < Goals.Length));
            spent += (price * funded) ?? 0;
        }
        return new(lines.ToArray(), energy, budget, spent);
    }
}

public sealed record PlanLine(StageGoal Goal, int? Price, int? Funded, string Reason, bool CanUp, bool CanDown)
{
    public string PriceText => Price?.ToString() ?? "—";
    public string FundedText => Funded?.ToString() ?? "—";
    public string SpentText => (Funded * Price)?.ToString() ?? "—";
    public bool More => Goal.Count < 99;
    public bool Less => Goal.Count > 1;
    public string FlagColor => Funded == Goal.Count ? "#177455" : "#A46621";
}

public sealed record Allocation(PlanLine[] Lines, int? Energy, int? Budget, int Spent)
{
    public int Requested => Lines.Sum(line => line.Goal.Count);
    public int Ready => Lines.Sum(line => line.Funded ?? 0);
    public int Unknown => Lines.Count(line => line.Price == null);
    public string ReadyText => $"{(Budget == null ? "—" : Ready.ToString())} / {Requested} 次";
    public string SpendText => Budget == null ? "—" : $"{Spent} / {Budget}";
    public string RemainingText => (Energy - Spent)?.ToString() ?? "—";
    public string Notes => Unknown > 0 ? $"{Unknown} 项待核对或未开放，未计入预算" :
        Budget == null ? "请在历练目录识别精力" :
        Ready == Requested ? "预算可覆盖全部计划" : $"按当前顺序，还有 {Requested - Ready} 次超出预算";
}

internal static class LocalStore
{
    public static T? Load<T>(string file) where T : class
    {
        var path = Path.Combine(Worker.UserFolder, file);
        return File.Exists(path) ? JsonSerializer.Deserialize<T>(File.ReadAllText(path)) : null;
    }

    public static void Save<T>(string file, T value)
    {
        Directory.CreateDirectory(Worker.UserFolder);
        var path = Path.Combine(Worker.UserFolder, file);
        var temporary = path + "." + Environment.ProcessId + ".tmp";
        File.WriteAllText(temporary, JsonSerializer.Serialize(value));
        File.Move(temporary, path, true);
    }

    public static bool StorageError(Exception ex) =>
        ex is IOException or UnauthorizedAccessException or JsonException;
}

public sealed partial class Workspace
{
    // Older files used device addresses as keys. A single existing entry is
    // unambiguous. Keep the original entries when the user saves a local plan.
    private const string LocalPlanKey = "$local";
    private static T? LocalPlan<T>(Dictionary<string,T> entries) where T : class =>
        entries.TryGetValue(LocalPlanKey,out var shared) ? shared :
        entries.Count==1 ? entries.Values.First() : null;
    private static bool NeedsChoice<T>(Dictionary<string,T> entries) =>
        entries.Count>1 && !entries.ContainsKey(LocalPlanKey);
    private static string[] LegacyKeys<T>(Dictionary<string,T> entries) =>
        NeedsChoice(entries) ? entries.Keys.Order().ToArray() : [];

    private Dictionary<string, DungeonPlan> plans = [];
    private const string PlanFile = "plans.json";
    public string[] LegacyMaterialKeys => LegacyKeys(plans);
    public bool HasLegacyPlans => NeedsFarmChoice || NeedsChoice(plans);
    internal string LegacyMaterialLabel(string key) =>
        $"材料估算 · {key} · {plans[key].Goals.Length} 个副本 · 预留 {plans[key].Reserve} 点";
    public void UseLegacyMaterial(string key)
    {
        if(NeedsChoice(plans) && plans.TryGetValue(key,out var plan))
            CommitPlan(plan,"已沿用旧材料估算",key);
    }
    private Catalogue? PlanScan => catalogue is { Serial.Length: > 0 } &&
        catalogue.Serial==HistorySerial && IsPcSerial(catalogue.Serial)==IsPc ? catalogue : null;
    public string PlanScanDate => NewerGoal ? $"培养清单 · {ShortTime(Target!.At)}" :
        PlanScan is {} scan ? $"本地记录 · {ShortTime(scan.At)}" : "本地参考目录";
    public bool CanAddStage => Idle;
    private DungeonPlan Plan => LocalPlan(plans) ?? DungeonPlan.Empty;
    public bool HasGoals => Plan.Goals.Length > 0;
    public int[] EnergyChoices { get; } = Enumerable.Range(0, 25).Select(x => x * 10).ToArray();
    public string[] CapChoices { get; } = ["不限", .. Enumerable.Range(1, 24).Select(x => (x * 10).ToString())];
    public string PlanFeedback { get; private set; } = "";
    public string PlanNotes => PlanFeedback.StartsWith("保存失败") ? PlanFeedback : Estimate.Notes;
    public int Reserve
    {
        get => Plan.Reserve;
        set { if (value != Reserve && EnergyChoices.Contains(value)) CommitPlan(Plan with { Reserve = value }); }
    }
    public int LimitIndex
    {
        get => Plan.Limit / 10;
        set { if (value != LimitIndex && value is >= 0 and <= 24) CommitPlan(Plan with { Limit = value * 10 }); }
    }

    private (DungeonPlan Plan, Catalogue? Scan, GrowthSnapshot? Goal, int? Energy) estimateKey;
    private Allocation? cachedAllocation;
    public Allocation Estimate
    {
        get
        {
            var scan = PlanScan;
            var observed = Online ? EnergyValue : scan?.Energy;
            int? energy = observed?.Split('/') is [var current, var total] &&
                int.TryParse(current, out var n) && n >= 0 && int.TryParse(total, out var maximum) && maximum > 0 ? n : null;
            var key = (Plan, scan, Target, energy);
            if (cachedAllocation == null || key != estimateKey)
            {
                estimateKey = key;
                cachedAllocation = Plan.Estimate(BudgetStages(scan), energy);
            }
            return cachedAllocation;
        }
    }

    private static Dictionary<string,DungeonPlan> ReadMaterialPlans()
    {
        var data=LocalStore.Load<Dictionary<string,DungeonPlan>>(PlanFile) ??
            (File.Exists(Path.Combine(Worker.UserFolder,PlanFile)) ? throw new JsonException() : []);
        if(data.Any(p => string.IsNullOrWhiteSpace(p.Key) || p.Value is not { Valid:true }))
            throw new JsonException("材料估算数据不完整");
        return data;
    }

    private void LoadPlans()
    {
        try
        {
            plans=ReadMaterialPlans();
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            Log("读取副本计划失败，请检查 plans.json。", "warning");
        }
    }

    private void CommitPlan(DungeonPlan next, string feedback = "已保存", string? legacyKey = null)
    {
        if (!Idle || !next.Valid) return;
        try
        {
            using var locked=LockPlans();
            var updated = ReadMaterialPlans();
            if (NeedsChoice(updated)!=NeedsChoice(plans) || !SamePlan(LocalPlan(updated),LocalPlan(plans)) ||
                (legacyKey!=null && !SamePlan(updated.GetValueOrDefault(legacyKey),next)))
            {
                plans=updated;
                PlanFeedback="材料估算已在其他窗口修改，请重试";
            }
            else
            {
                updated[LocalPlanKey] = next;
                LocalStore.Save(PlanFile, updated);
                plans = updated;
                PlanFeedback = feedback;
            }
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            PlanFeedback = "保存失败，请检查材料估算文件或运行中的任务";
            Log(PlanFeedback, "warning");
        }
        Changed();
    }

    private static bool SamePlan(DungeonPlan? left,DungeonPlan? right) =>
        left==null ? right==null : right!=null && left.Reserve==right.Reserve &&
        left.Limit==right.Limit && left.Goals.SequenceEqual(right.Goals);

    public void AddStage(StageInfo stage)
    {
        if (!CanAddStage || !DirectoryItems.Contains(stage)) return;
        IncludeStage(stage.Category, stage.Name);
    }

    private void IncludeStage(string group, string stage)
    {
        var goal = Plan.Goals.FirstOrDefault(g => g.Name == stage && g.Category == group);
        if (goal?.Count == 99 || (goal == null && Plan.Goals.Length == 100))
        {
            PlanFeedback = goal != null ? "该副本已达到 99 次" : "计划已达到 100 个副本";
            Changed(nameof(PlanFeedback));
            return;
        }
        if (goal != null) { EditGoal(goal, "more"); return; }
        CommitPlan(Plan with { Goals = [.. Plan.Goals, new(group, stage, 1)] },
            $"已加入「{stage}」");
    }

    public void EditGoal(StageGoal goal, string action)
    {
        var list = Plan.Goals.ToList();
        int i = list.IndexOf(goal);
        if (i < 0 || Busy) return;
        switch (action)
        {
            case "more" when goal.Count < 99: list[i] = goal with { Count = goal.Count + 1 }; break;
            case "less" when goal.Count > 1: list[i] = goal with { Count = goal.Count - 1 }; break;
            case "up" when i > 0: (list[i], list[i-1]) = (list[i-1], list[i]); break;
            case "down" when i + 1 < list.Count: (list[i], list[i+1]) = (list[i+1], list[i]); break;
            case "remove": list.RemoveAt(i); break;
            default: return;
        }
        CommitPlan(Plan with { Goals = list.ToArray() },
            action is "more" or "less" ? $"{goal.Name} · {list[i].Count} 次" : "已保存");
    }
}
