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
        Check(all.ChecksOnly() is {ClaimMail:false,ClaimSign:false,ClaimWarrant:false,ClaimLevels:false,ClaimEstate:false},
            "Check-only options must exclude all claims");
        var oldTimer=new TimerPlan(Guid.NewGuid(),"device",true,9,0,[DayOfWeek.Wednesday],["enter","warrant"],true);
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
        Check(fire is { UseClaims: false, Tasks: ["enter", "mail", "sign"] }, "Wrong scheduled tasks");
        Check(fire!.RunOptions(claims) is { ClaimMail: false, ClaimSign: false } &&
            (fire with { UseClaims = true }).RunOptions(claims) == (claims with {ClaimLevels=false,ClaimWarrant=false}),
            "An old mail/sign timer must not inherit new Warrant permissions");
        Check(!fire!.Matches(fire with { UseClaims = true }) && !fire.Matches(fire with { Serial = "another" }),
            "Unexpected changes to the stored timer must invalidate a run");
        Check(vm.TakeDue(tomorrow.AddSeconds(2)) == null && second.TakeDue(tomorrow.AddSeconds(3)) == null, "Duplicate timer");
        vm.FinishTimer(fire,null,"模拟器启动超时");
        Check(vm.TimerResult.Contains("未开始 · 模拟器启动超时") &&
            new Workspace().TimerResult==vm.TimerResult, "Lost startup failure after reserving the slot");
        second.FinishTimer(fire,null,"stale worker");
        Check(new Workspace().TimerResult==vm.TimerResult,"Late callback replaced a finished timer");
        Check(fire!.After(tomorrow) == tomorrow.AddDays(7), "Weekly rollover");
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
        Check(planned?.Instance==target.Key && vm.BoundPlayer(planned.Serial),"Stopped instance cannot auto-start");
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
        var timed = vm.TimedTasks.Single(t=>t.Id=="battle");
        Check(!timed.Selected && vm.TimedTasks.All(t=>t.Id!="dungeon"), "Unrequested combat");
        timed.Selected = true;
        vm.BattleCapIndex = 12;
        vm.BattleReward = "double";
        vm.MoveTask(vm.BattleTask,0);
        vm.TimerAutoLaunch=false;
        vm.TimerCloseAfterRun=true;
        var next = tomorrow.AddDays(28);
        Check(vm.SaveTimer(next.AddMinutes(-5)), "Combat timer save failed");
        vm.BattleReward = "single";
        vm.BattleCapIndex = 3;
        vm.RestoreTaskOrder();
        vm.TimerAutoLaunch=true;
        vm.TimerCloseAfterRun=false;
        var run = vm.TakeDue(next);
        Check(run is { Battle: { Rounds: 2, Reward: "double", Maximum: 120 }, Tasks: ["enter","battle","mail","sign"],AutoLaunch:false,CloseAfterRun:true },
            "Combat schedule did not snapshot the confirmed settings");
        Check(!(run! with { Battle=null }).Valid && !run!.Matches(run with { Battle=vm.Practice }), "Modified timer accepted");
        var later=next.AddDays(7);
        vm.DailyStage="燃烧实验";
        vm.DailyTier=2;
        vm.DailyMode="party";
        vm.ClaimWarrant=true;
        vm.ClaimLevels=true;
        vm.UseOneStabilizer=true;
        vm.FillDailyTimer();
        Check(vm.TakeDue(next.AddSeconds(5))==null && vm.TimerClaims && vm.TimerBattleSelected,"Daily draft fired or did not fill");
        Check(vm.QueueButton.Contains(vm.QueueCount+" 项") && vm.TimedTasks.All(t=>t.Selected),
            "Incorrect daily draft or primary queue scope");
        vm.BattleCapIndex=18;
        vm.BattleReward="double";
        var plannedSettings=vm.Practice;
        Check(vm.SaveTimer(later.AddMinutes(-2)),"Failed to save daily preset");
        vm.DailyStage="实战锻炼";
        vm.DailyTier=1;
        vm.BattleCapIndex=0;
        var loaded=vm.TakeDue(later);
        Check(loaded is {DailyStage:null,Battle:{Rounds:3,Refill:false,Reward:"double"}} &&
            loaded.Battle==plannedSettings && loaded.RunOptions(all) is { ClaimWarrant:true,ClaimLevels:true } &&
            loaded.Tasks.SequenceEqual(vm.DailyBattleQueue) && !(loaded with {Battle=loaded.Battle with {Refill=true}}).Valid,
            "Daily timer did not snapshot the plan or enabled an item.");
        var legacy=loaded! with {Version=4, DailyStage="燃烧实验", Battle=vm.SingleBattle};
        var upgraded=legacy.MigrateLegacyDaily();
        Check(!legacy.Valid && upgraded.Valid && upgraded.Battle==null && upgraded.DailyStage==null &&
            upgraded.Tasks.SequenceEqual(legacy.Tasks.Where(t=>t!="battle")) && upgraded.LastSlot==legacy.LastSlot &&
            upgraded.Enabled==legacy.Enabled && upgraded.Serial==legacy.Serial && upgraded.UseClaims==legacy.UseClaims &&
            loaded.MigrateLegacyDaily()==loaded, "Legacy timer was converted into a full spending plan.");
        var scheduledRun = new Record("test","device","已完成","03:15",
            loaded!.Tasks.Select(k=>new StepResult(k,k,"已完成","","done")).ToArray(),[],
            loaded.Serial,all,"定时运行");
        vm.FinishTimer(loaded,scheduledRun,"");
        Check(vm.TimerResult.Contains("已完成 · 03:15") && vm.TimerScope.Contains(plannedSettings.Budget) &&
            vm.TimerDetails.Contains("活动签到") && new Workspace().TimerResult==vm.TimerResult &&
            vm.TakeDue(later.AddSeconds(30))==null, "No durable daily result or changed the scheduled target");
        vm.UseOneStabilizer=false;
        vm.ClaimWarrant=false;
        var original=vm.Startup;
        var previousAddress=vm.DeviceAddress;
        vm.SaveStartup(original with {Platform=1});
        vm.DeviceAddress="pc-cn-0123456789abcdef";
        Check(vm.PcReady && vm.TaskIdle && !vm.AndroidIdle && vm.CanRunDaily &&
              vm.FarmEditable && vm.TakeDue(later.AddDays(7))==null,
              "PC could not prepare a daily or consumed the Android schedule");
        var pcDue=later.AddDays(14);
        vm.TimerClaims=false;
        Check(vm.SaveTimer(pcDue.AddMinutes(-2)), "PC daily schedule was not saved");
        var pcRun=vm.TakeDue(pcDue);
        Check(pcRun is { Instance:"", DailyStage:null, Battle:{Rounds:4, Reward:"double", Maximum:240, Refill:false} } && pcRun.Battle==vm.Practice &&
              pcRun.Serial==vm.DeviceAddress && !pcRun.RunOptions(all).ClaimWarrant &&
              vm.TakeDue(pcDue.AddSeconds(1))==null, "PC timer expanded the budget, claimed or repeated");
        vm.DeviceAddress="pc-cn-abcdef1234567890";
        Check(vm.TakeDue(pcDue.AddDays(7))==null, "PC timer followed a different installation");
        vm.SaveStartup(original);
        vm.DeviceAddress=previousAddress;
        Check(vm.TakeDue(pcDue.AddDays(14))==null,"Android executed a PC schedule");
    }
}
