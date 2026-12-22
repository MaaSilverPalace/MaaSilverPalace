namespace MSA;

public sealed partial class Workspace
{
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
    public bool HasQueue => OrderedTasks.Any(row=>row.Selected) || (AutoLaunch && !CloseAfterRun);

    // The worker always checks the game screen, even when launch is disabled.
    // Shutdown runs only on success, through the worker's closeAfterRun flag.
    public string[] QueueTasks => HasQueue ? ["enter", .. OrderedTasks.Where(row=>row.Selected).Select(row=>row.Id)] : [];

    public string[] TaskOrder => OrderedTasks.Select(row=>row.Id).ToArray();
    public TaskRow[] RowsFor(IEnumerable<string> ids) =>
        ids.Select(id=>AllTasks.Single(row=>row.Id==id)).ToArray();

    // Restore the order independently of the selection. Ignore obsolete/duplicate ids.
    private void ApplyTaskOrder(IEnumerable<string> ids)
    {
        var byId=Tasks.Skip(1).ToDictionary(row=>row.Id);
        OrderedTasks=ids.Concat(Tasks.Skip(1).Select(row=>row.Id))
            .Where(id=>id!=null && byId.ContainsKey(id)).Distinct().Select(id=>byId[id]).ToArray();
        QueueRows=[EnterTask, .. OrderedTasks, ExitTask];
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
