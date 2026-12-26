using MSA;

internal static class PlanningChecks
{
    public static void Run(Workspace vm)
    {
        static void Check(bool valid, string reason)
        {
            if (!valid) throw new InvalidOperationException(reason);
        }

        var reset = new DateTimeOffset(2026,12,17,4,0,0,TimeSpan.FromHours(8));
        Check(Workspace.GameDayStart(reset.AddTicks(-1).LocalDateTime)==reset.AddDays(-1).LocalDateTime &&
            Workspace.GameDayStart(reset.AddHours(-4).LocalDateTime)==reset.AddDays(-1).LocalDateTime &&
            Workspace.GameDayStart(reset.LocalDateTime)==reset.LocalDateTime,"CN server day boundary");
        var budget = new DungeonPlan(10, 0, [new("日常筹备","A",2), new("行装整顿","B",2)]);
        StageInfo[] stages = [new("日常筹备","A","",60,"前往"),new("行装整顿","B","",30,"前往")];
        var quote = budget.Estimate(stages, 100);
        Check(quote is { Ready: 2, Spent: 90, Budget: 90 }, "Cheaper stage should still fit");
        Check(budget.Estimate(stages, null).Budget == null, "Unknown energy");
        Check(budget.Estimate(stages, 5).Budget == 0, "Reserve underflow");
        Check(budget.Estimate([stages[0], stages[0], stages[1] with { Entry = "未解锁" }], 240).Unknown == 2, "Uncertain stage");
        Check(!(budget with { Goals = [new("A","B",100)] }).Valid, "Invalid quantity");
        Check(!new TimerPlan(Guid.NewGuid(), "x", true, 10, 30, [DayOfWeek.Friday], ["enter","practice"], true).Valid,
            "Practice in timer");
        var claims = vm.Options with { ClaimMail = true, ClaimSign = true };
        var all = claims with { ClaimWarrant=true, ClaimLevels=true, WarrantTabs=["day","week","season"] };
        var weekOnly = all with { WarrantTabs=["week"] };
        Check(all.WithoutClaims() is {ClaimMail:false,ClaimSign:false,ClaimWarrant:false,ClaimLevels:false,ClaimEstate:false},
            "Check-only options must exclude all claims");
        var oldTimer=new TimerPlan(Guid.NewGuid(),"device",true,9,0,[DayOfWeek.Wednesday],["enter","warrant"],true);
        var oldSign=oldTimer with { Tasks=["enter","sign","mail"] };
        Check(oldSign.LegacyTasks(["mail"]) is ["enter","mail"] && oldSign.LegacyTasks(["sign","mail"]) is ["enter","sign","mail"] &&
            (oldSign with { Tasks=["enter","sign"] }).LegacyTasks(["mail"]).Length==0 &&
            (oldSign with {UseClaims=false}).LegacyTasks(["mail","sign"]).Length==0, "Legacy timer re-enabled disabled sign-in.");
        var limitedTimer=oldTimer with {Version=2,WarrantClaims=["day"]};
        var bothTimer=limitedTimer with {Version=4,ClaimLevels=true};
        Check(!oldTimer.RunOptions(all).ClaimLevels &&
            !limitedTimer.RunOptions(all).ClaimLevels && !(limitedTimer with {ClaimLevels=true}).Valid &&
            bothTimer.Valid && !bothTimer.Matches(limitedTimer) && bothTimer.RunOptions(all).ClaimLevels &&
            !bothTimer.RunOptions(all with {ClaimLevels=false}).ClaimLevels &&
            !(bothTimer with {UseClaims=false}).Valid, "Level rewards broadened an old timer or inspection");
        Check(!oldTimer.RunOptions(all).ClaimWarrant && limitedTimer.Valid &&
            limitedTimer.RunOptions(all) is {ClaimWarrant:true,WarrantTabs:["day"]} &&
            !limitedTimer.RunOptions(weekOnly).ClaimWarrant && !limitedTimer.Matches(oldTimer) &&
            !(limitedTimer with {Tasks=["enter"]}).Valid &&
            !(limitedTimer with {WarrantClaims=["other"]}).Valid, "Chronicle timer permission changed");
        var tomorrow = DateTime.Today.AddDays(1).AddHours(9).AddMinutes(15);
        vm.Hour = 9;
        vm.Minute = 15;
        Check(vm.TimerInfo.Contains("未保存"), "Edited timer shows as saved");
        foreach (var day in vm.Days) day.Selected = false;
        Check(!vm.SaveTimer(DateTime.Now), "Empty weekdays accepted");
        vm.Days.Single(t => int.Parse(t.Id) == (int)tomorrow.DayOfWeek).Selected = true;
        Check(vm.SaveTimer(DateTime.Now), "Could not enable timer");
        var second = new Workspace { Online = true, DeviceAddress = vm.DeviceAddress };
        Check(vm.TakeDue(tomorrow.AddSeconds(-1)) == null, "Early timer");
        var fire = vm.TakeDue(tomorrow);
        Check(fire is { Plan.FollowsQueue:true, Tasks: ["enter", "mail", "sign"] } &&
              fire.Options.ClaimSign && fire.Options.ClaimMail,
            "Wrong scheduled tasks or options");
        var saved = fire!.Plan;
        Check(saved.Tasks.Length==0 && !saved.Matches(saved with { UseClaims = true }) &&
            !saved.Matches(saved with { Serial = "another" }) && !(saved with {Tasks=["enter","gift"]}).Valid,
            "Unexpected changes to the stored timer must invalidate a run");
        Check(vm.TakeDue(tomorrow.AddSeconds(2)) == null && second.TakeDue(tomorrow.AddSeconds(3)) == null, "Duplicate timer");
        vm.FinishTimer(fire,null,"模拟器启动超时");
        Check(vm.TimerResult.Contains("未开始 · 模拟器启动超时") &&
            new Workspace().TimerResult==vm.TimerResult, "Lost startup failure after reserving the slot");
        second.FinishTimer(fire,null,"stale worker");
        Check(new Workspace().TimerResult==vm.TimerResult,"Late callback replaced a finished timer");
        Check(saved.After(tomorrow) == tomorrow.AddDays(7), "Weekly rollover");
        second.DeviceAddress = "not-the-target";
        Check(second.TakeDue(tomorrow.AddDays(7)) == null && second.TimerResult.Contains("未连接"), "Wrong serial");
        vm.FinishTimer(fire,null,"old result");
        Check(new Workspace().TimerResult==second.TimerResult,"Late update replaced a new slot");
        vm.Busy = true;
        Check(vm.TakeDue(tomorrow.AddDays(7)) == null && vm.TakeDue(tomorrow.AddDays(14)) == null &&
            vm.TimerResult.Contains("正在运行"), "Busy timer");
        vm.Busy = false;
        Check(vm.TakeDue(tomorrow.AddDays(21).AddMinutes(2)) == null && vm.TimerResult.Contains("错过"), "Late catch-up");
        vm.TimerEnabled = false;
        vm.Online = false;
        Check(vm.SaveTimer(tomorrow.AddDays(22)) && vm.TakeDue(tomorrow.AddDays(28)) == null, "Could not disable offline");
        Check(second.TakeDue(tomorrow.AddDays(28)) == null, "Old window executed stale timer");
        var target=vm.PlayerChoice ?? throw new InvalidOperationException("Missing player fixture");
        tomorrow=tomorrow.AddDays(35);
        vm.Online=true;
        vm.TimerEnabled=true;
        Check(vm.SaveTimer(tomorrow.AddMinutes(-5)), "Missing instance binding");
        vm.Online=false;
        var planned=vm.TakeDue(tomorrow);
        Check(planned?.Plan.Instance==target.Key && vm.BoundPlayer(planned.Plan.Serial),"Stopped instance cannot auto-start");
        vm.SaveStartup(vm.Startup with { Trigger=2 });
        Check(vm.TakeDue(tomorrow.AddDays(7))==null, "Manual-only player started automatically");
        vm.SaveStartup(vm.Startup with { Trigger=0,Platform=1 });
        Check(vm.TakeDue(tomorrow.AddDays(14))==null, "PC mode executed Android schedule");
        vm.SaveStartup(vm.Startup with {Platform=0});
        var another=target with { Key="ld/fixture/5" };
        vm.SetPlayers([another,target]);
        vm.PickPlayer(another);
        vm.PlayerConnected(another,target.Serial);
        vm.Online=true;
        Check(vm.TakeDue(tomorrow.AddDays(21))==null,"Same ADB port was reused by another instance");
        Check(!vm.BattleTask.Selected, "Unrequested combat");
        var next = tomorrow.AddDays(28);
        Check(vm.SaveTimer(next.AddMinutes(-5)), "Timer save failed");
        vm.BattleTask.Selected = true;
        vm.BattleCapIndex = 12;
        vm.BattleReward = "double";
        vm.MoveTask(vm.BattleTask,0);
        vm.AutoLaunch=false;
        vm.CloseAfterRun=true;
        vm.ResourceTask.Selected=true;
        vm.Tasks.Single(t=>t.Id=="mail").Selected=true;
        vm.Tasks.Single(t=>t.Id=="sign").Selected=false;
        vm.StabilizerMode=2;
        var run = vm.TakeDue(next);
        Check(run is { Battle: { Rounds:2, Reward:"double", Maximum:120, Refill:true },
            Tasks:["enter","battle","mail","resources"], AutoLaunch:false, CloseAfterRun:true, Options:{ClaimMail:true} },
            "Timer did not follow post-save reordering, launch and battle settings");
        vm.Tasks.Single(t=>t.Id=="sign").Selected=true;
        Check(vm.NextBattle.Refill, "Timer consumed manual stabilizer permission");
        vm.RestoreTaskOrder();
        vm.AutoLaunch=true;
        vm.CloseAfterRun=false;
        vm.ResourceTask.Selected=false;
        var later=next.AddDays(7);
        vm.ClaimWarrant=true;
        vm.ClaimLevels=true;
        foreach (var task in vm.OrderedTasks) task.Selected=true;
        vm.MoveTask(vm.Tasks.Single(t=>t.Id=="gift"),0);
        vm.BattleCapIndex=18;
        var plannedSettings=vm.NextBattle;
        var loaded=vm.TakeDue(later);
        Check(loaded is {Battle:{Rounds:3,Refill:true,Reward:"double"},Options:{ClaimWarrant:true,ClaimLevels:true}} &&
            loaded.Battle==plannedSettings && loaded.Tasks.SequenceEqual(vm.QueueTasks) &&
            loaded.Tasks is ["enter","gift","mail","sign","estate","battle","roam","warrant","coffee"],
            "Timer did not run the complete queue in its current order.");
        var legacy=oldTimer with { Version=4, DailyStage="燃烧实验", Battle=vm.SingleBattle, Tasks=vm.DailyBattleQueue };
        var upgraded=legacy.MigrateLegacyDaily();
        Check(!legacy.Valid && upgraded.Valid && upgraded.Battle==null && upgraded.DailyStage==null &&
            upgraded.Tasks.SequenceEqual(legacy.Tasks.Where(t=>t!="battle")) && upgraded.LastSlot==legacy.LastSlot &&
            upgraded.Enabled==legacy.Enabled && upgraded.Serial==legacy.Serial && upgraded.UseClaims==legacy.UseClaims,
            "Legacy timer was converted into a full spending plan.");
        vm.RoamTask.Selected=false;
        var scheduledRun = new Record("test","device","已完成","03:15",
            loaded!.Tasks.Select(k=>new StepResult(k,k,"已完成","","done")).ToArray(),[],
            loaded.Plan.Serial,all,"定时运行");
        vm.FinishTimer(loaded,scheduledRun,"");
        Check(vm.TimerResult.Contains("已完成 · 03:15") && vm.TimerDetails.Contains(plannedSettings.Budget) &&
            vm.TimerDetails.Contains("活动签到") && new Workspace().TimerResult==vm.TimerResult &&
            vm.TakeDue(later.AddSeconds(30))==null, "No durable daily result or changed the scheduled target");
        vm.StabilizerMode=0;
        vm.BattleCapIndex=0;
        vm.ClaimWarrant=false;
        var original=vm.Startup;
        var previousAddress=vm.DeviceAddress;
        vm.SaveStartup(original with {Platform=1});
        vm.DeviceAddress="pc-cn-0123456789abcdef";
        Check(vm.PcReady && vm.TaskIdle && !vm.AndroidIdle && vm.CanRunDaily &&
              vm.FarmEditable && vm.TakeDue(later.AddDays(7))==null,
              "PC could not prepare a daily or consumed the Android schedule");
        var pcDue=later.AddDays(14);
        Check(vm.SaveTimer(pcDue.AddMinutes(-2)), "PC daily schedule was not saved");
        var pcRun=vm.TakeDue(pcDue);
        Check(pcRun is { Plan.Instance:"", Battle:{Rounds:4, Reward:"double", Maximum:240, Refill:false} } && pcRun.Battle==vm.Practice &&
              pcRun.Plan.Serial==vm.DeviceAddress && !pcRun.Options.ClaimWarrant &&
              vm.TakeDue(pcDue.AddSeconds(1))==null, "PC timer expanded the budget, claimed or repeated");
        foreach(var task in vm.QueueRows) task.Selected=false;
        Check(vm.TakeDue(pcDue.AddDays(7))==null && vm.TimerResult.Contains("队列为空"),
            "Deselected queue launched the game or consumed resources");
        vm.AutoLaunch=true;
        Check(vm.TakeDue(pcDue.AddDays(14)) is {Tasks:["enter"], Battle:null, AutoLaunch:true, CloseAfterRun:false},
            "A launch-only queue did not work");
        vm.DeviceAddress="pc-cn-abcdef1234567890";
        Check(vm.TakeDue(pcDue.AddDays(21))==null, "PC timer followed a different installation");
        vm.SaveStartup(original);
        vm.DeviceAddress=previousAddress;
        Check(vm.TakeDue(pcDue.AddDays(28))==null,"Android executed a PC schedule");
    }
}
