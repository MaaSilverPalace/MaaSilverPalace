namespace MSA;

public sealed partial class Workspace
{
    public TaskRow ResourceTask { get; } = new("resources", "资源检查", "查看精力和空闲行程的回满时间");
    public TaskRow ExitTask { get; } = new("exit", "关闭游戏", "任务全部成功后退出");
    public bool CloseAfterRun
    {
        get => ExitTask.Selected;
        set => ExitTask.Selected=value;
    }

    public TaskRow RoamTask => Tasks.Single(t=>t.Id=="roam");
    public TaskRow[] OrderedTasks { get; private set; } = [];
    public TaskRow[] QueueRows { get; private set; } = [];
    public int QueueCount => QueueRows.Count(row=>row.Selected);
    public string QueueCountText => $"{QueueCount} / {QueueRows.Length}";
    public string[] SelectedQueue => QueueRows.Where(row=>row.Selected).Select(row=>row.Id).ToArray();
    private IEnumerable<TaskRow> QueueJobs => OrderedTasks.Append(ResourceTask);
    public bool HasQueue => QueueJobs.Any(row=>row.Selected) || (AutoLaunch && !CloseAfterRun);

    // The worker always checks the game screen, even when launch is disabled.
    // Shutdown runs only on success, through the worker's closeAfterRun flag.
    public string[] QueueTasks => HasQueue ? ["enter", .. QueueJobs.Where(row=>row.Selected).Select(row=>row.Id)] : [];

    internal string? SavedQueueError(string scan, string? serial)
    {
        if (scan != "done" || Busy || !PcReady || serial == null || !MatchesDevice(serial) || GameVersion == "未安装")
            return "PC 检测未完成或设备不匹配";
        try
        {
            using var locked = ScheduleLock();
            if (LoadSchedule() is { Enabled:true }) return "已有启用的定时计划";
            // QueueCurrent alone also accepts a new workspace's in-memory defaults.
            if (LocalStore.Load<StartupSettings>(StartupFile) != Startup ||
                storedSettings is not { Selected.Length:>0, Options:not null } saved ||
                !HasQueue || !saved.Selected.SequenceEqual(SelectedQueue) ||
                !QueueCurrent() || QueueKey(saved) != QueueKey(SettingsSnapshot()) ||
                !ActivitySettingsCurrent(QueueTasks))
                return "保存的设备或任务设置缺失、无效或已改变";
            if (BattleTask.Selected && (!NextBattle.Valid || farmError != "" || NeedsFarmChoice ||
                LocalPlan(ReadFarms())?.Revision != CurrentFarm?.Revision))
                return "刷本计划无效或已改变";
            return null;
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            return "无法核对已保存的任务配置";
        }
    }

    public string[] TaskOrder => OrderedTasks.Select(row=>row.Id).ToArray();
    public TaskRow[] RowsFor(IEnumerable<string> ids) =>
        ids.Select(id=>AllTasks.Single(row=>row.Id==id)).ToArray();

    // Restore the order independently of the selection. Ignore obsolete/duplicate ids.
    private void ApplyTaskOrder(IEnumerable<string> ids)
    {
        var byId=Tasks.Skip(1).ToDictionary(row=>row.Id);
        OrderedTasks=ids.Concat(Tasks.Skip(1).Select(row=>row.Id))
            .Where(id=>id!=null && byId.ContainsKey(id)).Distinct().Select(id=>byId[id]).ToArray();
        QueueRows=[EnterTask, .. QueueJobs, ExitTask];
    }

    public void MoveTask(TaskRow row,int target)
    {
        int from=Array.IndexOf(OrderedTasks,row);
        if (!Idle || from<0 || target<0 || target>=OrderedTasks.Length || target==from) return;
        var ids=TaskOrder.ToList();
        ids.RemoveAt(from);
        ids.Insert(target,row.Id);
        SaveTaskOrder(ids);
    }

    public void RestoreTaskOrder() => SaveTaskOrder(Tasks.Skip(1).Select(t=>t.Id));

    private void SaveTaskOrder(IEnumerable<string> ids)
    {
        if (!Idle) return;
        var previous=TaskOrder;
        if (previous.SequenceEqual(ids)) return;
        editing ??= Editing;
        ApplyTaskOrder(ids);
        if (!SaveSettings())
        {
            ApplyTaskOrder(previous);
            Log("任务顺序保存失败，已恢复原顺序","warning");
        }
        Changed();
    }
}
