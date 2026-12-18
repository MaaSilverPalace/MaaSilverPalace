namespace MSA;

public sealed partial class Workspace
{
    public TaskRow ExitTask { get; } = new("exit", "关闭游戏", "任务全部成功后退出");
    public bool CloseAfterRun
    {
        get => ExitTask.Selected;
        set => ExitTask.Selected=value;
    }

    public TaskRow RoamTask { get; } = new("roam","城中漫游","领取任务奖励和活跃度宝箱");
    public TaskRow[] OrderedTasks { get; private set; } = [];
    public TaskRow[] AvailableSingles { get; private set; } = [];
    public bool HasAvailableSingles => AvailableSingles.Length!=0;
    public TaskRow[] QueueRows { get; private set; } = [];
    public int QueueCount => QueueRows.Count(row=>row.Selected);
    public string QueueCountText => $"{QueueCount} / {QueueRows.Length}";
    public string[] SelectedQueue => QueueRows.Where(row=>row.Selected).Select(row=>row.Id).ToArray();
    public bool HasQueue => OrderedTasks.Any(row=>row.Selected) || (AutoLaunch && !CloseAfterRun);

    // The worker always checks the game screen, even when launch is disabled.
    // Shutdown runs only on success, through the worker's closeAfterRun flag.
    public string[] QueueTasks => HasQueue ? ["enter", .. OrderedTasks.Where(row=>row.Selected).Select(row=>row.Id)] : [];

    private string[] SavedOrder => OrderedTasks.Select(row=>row.Id).ToArray();
    public string[] TaskOrder => DailyTasks.Select(row=>row.Id).ToArray();
    public TaskRow[] RowsFor(IEnumerable<string> ids) =>
        ids.Select(id=>AllTasks.Single(row=>row.Id==id)).ToArray();

    // Restore the order independently of the selection. Ignore obsolete/duplicate ids.
    private void ApplyTaskOrder(IEnumerable<string> ids)
    {
        var daily=Tasks.Skip(1).ToArray();
        var byId=daily.Concat(SingleTasks).Append(RoamTask).ToDictionary(row=>row.Id);
        var ordered=ids.Concat(daily.Select(row=>row.Id))
            .Where(id=>id!=null && byId.ContainsKey(id)).Distinct().Select(id=>byId[id]).ToList();
        // Older settings only have daily tasks. Keep their relative order and selections.
        if (!ordered.Contains(RoamTask)) ordered.Insert(ordered.Count/2+1,RoamTask);
        OrderedTasks=ordered.ToArray();
        DailyTasks=OrderedTasks.Where(daily.Contains).ToArray();
        AvailableSingles=SingleTasks.Except(OrderedTasks).ToArray();
        QueueRows=[EnterTask, .. OrderedTasks, ExitTask];
        var timed=TimedTasks.ToDictionary(row=>row.Id);
        TimedTasks=DailyTasks.Select(row=>timed[row.Id]).ToArray();
    }

    public void MoveTask(TaskRow row,int target)
    {
        int from=Array.IndexOf(OrderedTasks,row);
        if (!Idle || from<0 || target<0 || target>=OrderedTasks.Length || target==from) return;
        var ids=SavedOrder.ToList();
        ids.RemoveAt(from);
        ids.Insert(target,row.Id);
        SaveTaskOrder(ids);
    }

    public void AddSingle(TaskRow row,int target)
    {
        if (!Idle || !AvailableSingles.Contains(row) || target<0 || target>OrderedTasks.Length) return;
        var ids=SavedOrder.ToList();
        ids.Insert(target,row.Id);
        SaveTaskOrder(ids,row,true);
    }

    public void RemoveSingle(TaskRow row)
    {
        if (!Idle || !SingleTasks.Contains(row) || !OrderedTasks.Contains(row)) return;
        SaveTaskOrder(SavedOrder.Where(id=>id!=row.Id),row,false);
    }

    public void RestoreTaskOrder() =>
        SaveTaskOrder(Tasks.Skip(1).Concat(OrderedTasks.Where(t=>t.IsSingle)).Select(t=>t.Id));

    private void SaveTaskOrder(IEnumerable<string> ids,TaskRow? changed=null,bool select=false)
    {
        if (!Idle) return;
        var previous=SavedOrder;
        var daily=TaskOrder;
        if (previous.SequenceEqual(ids)) return;
        editing ??= Editing;
        bool wasSelected=changed?.Selected==true;
        void Select(bool value)
        {
            if(changed==null) return;
            changed.SelectionChanged=null;
            changed.Selected=value;
            changed.SelectionChanged=UpdateSelection;
        }
        ApplyTaskOrder(ids);
        Select(select);
        if (!SaveSettings())
        {
            ApplyTaskOrder(previous);
            Select(wasSelected);
            Log("任务顺序保存失败，已恢复原顺序","warning");
        }
        else if (schedule!=null && !daily.SequenceEqual(TaskOrder)) TimerEdited();
        Changed();
    }
}
