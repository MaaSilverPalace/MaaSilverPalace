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
        var record = new Record("", "", "", "",
            [new("enter", "", "已完成", ""), new("mail", "", "无需领取", ""),
             new("sign", "", "需处理", ""), new("estate", "", "未执行", "")], [], "", vm.Options.ChecksOnly());
        Check(record.CanResume && record.ReplayTasks(true) is ["enter","sign","estate"], "Retry repeated finished tasks");
        foreach (var id in new[] { "dungeon", "battle" })
            Check(!new Record("", "", "", "", [new(id,"","需处理","")], []).CanReplay, "Unsafe history replay");
        var claims = vm.Options with { ClaimMail = true, ClaimSign = true };
        var all = claims with { ClaimWarrant=true, ClaimLevels=true, WarrantTabs=["day","week","season"] };
        var dayOnly = all with { WarrantTabs=["day"] };
        var weekOnly = all with { WarrantTabs=["week"] };
        Check(!all.ChecksOnly().ClaimWarrant && !record.ReplayOptions(all).ClaimWarrant &&
            !(record with { Options = dayOnly }).ReplayOptions(weekOnly).ClaimWarrant &&
            (record with { Options = all }).ReplayOptions(dayOnly) is { ClaimWarrant:true,WarrantTabs:["day"] },
            "A check or history retry escalated Chronicle permissions");
        var oldTimer=new TimerPlan(Guid.NewGuid(),"device",true,9,0,[DayOfWeek.Wednesday],["enter","warrant"],true);
        var limitedTimer=oldTimer with {Version=2,WarrantClaims=["day"]};
        var bothTimer=limitedTimer with {Version=4,ClaimLevels=true};
        Check(!all.ChecksOnly().ClaimLevels && !record.ReplayOptions(all).ClaimLevels &&
            !(record with { Options=all }).ReplayOptions(all with { ClaimLevels=false }).ClaimLevels &&
            (record with { Options=all }).ReplayOptions(all).ClaimLevels && !oldTimer.RunOptions(all).ClaimLevels &&
            !limitedTimer.RunOptions(all).ClaimLevels && !(limitedTimer with {ClaimLevels=true}).Valid &&
            bothTimer.Valid && !bothTimer.Matches(limitedTimer) && bothTimer.RunOptions(all).ClaimLevels &&
            !bothTimer.RunOptions(all with {ClaimLevels=false}).ClaimLevels &&
            !(bothTimer with {UseClaims=false}).Valid, "Level rewards broadened a replay, old timer or inspection");
        Check(!oldTimer.RunOptions(all).ClaimWarrant && limitedTimer.Valid &&
            limitedTimer.RunOptions(all) is {ClaimWarrant:true,WarrantTabs:["day"]} &&
            !limitedTimer.RunOptions(weekOnly).ClaimWarrant && !limitedTimer.Matches(oldTimer) &&
            !(limitedTimer with {Tasks=["enter"]}).Valid &&
            !(limitedTimer with {WarrantClaims=["other"]}).Valid, "Chronicle timer permission changed");
        Check(record.ReplayOptions(claims) is { ClaimMail: false, ClaimSign: false }, "Check-only replay escalated");
        Check((record with { Options = claims }).ReplayOptions(vm.Options.ChecksOnly()) is { ClaimMail: false, ClaimSign: false },
            "Replay ignored current restrictions");
        Check((record with { Options = null }).ReplayOptions(claims) is { ClaimMail: false, ClaimSign: false },
            "Legacy record escalated");
        Check(!(record with { Options = claims with { Events = ["opening"] } }).ReplayOptions(
            claims with { Events = ["fortnight"] }).ClaimSign, "Unselected sign event could be claimed");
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
        var retry=record with {Serial=target.Serial, Instance=target.Key};
        var legacyRetry=retry with {Instance=""};
        Check(vm.MatchesReplayDevice(retry,null) && !vm.MatchesReplayDevice(legacyRetry,null) &&
            !vm.MatchesReplayDevice(retry with {Serial="wrong"},null) &&
            !vm.MatchesReplayDevice(retry,"wrong") && !vm.MatchesReplayDevice(retry with {Instance="different"},null),
            "Retry accepted the wrong player or an offline serial without a binding");
        vm.SaveStartup(vm.Startup with { Trigger=2 });
        Check(!vm.MatchesReplayDevice(retry,null),"A retry bypassed manual startup");
        vm.Online=true;
        Check(vm.MatchesReplayDevice(legacyRetry,target.Serial) && vm.MatchesReplayDevice(retry,target.Serial) &&
            !vm.MatchesReplayDevice(retry,"different"), "Online retry did not verify the live ADB serial");
        vm.Online=false;
        Check(vm.TakeDue(tomorrow.AddDays(7))==null, "Manual-only player started automatically");
        vm.SaveStartup(vm.Startup with { Trigger=0,Platform=1 });
        Check(vm.TakeDue(tomorrow.AddDays(14))==null, "PC mode executed Android schedule");
        vm.SaveStartup(vm.Startup with {Platform=0});
        var another=target with { Key="ld/fixture/5" };
        vm.SetPlayers([another,target]);
        vm.PickPlayer(another);
        vm.PlayerConnected(another,target.Serial);
        vm.Online=true;
        Check(!vm.MatchesReplayDevice(retry,target.Serial),"Same port on another emulator accepted a bound retry");
        Check(vm.TakeDue(tomorrow.AddDays(21))==null,"Same ADB port was reused by another instance");
        var timed = vm.TimedTasks.Single(t=>t.Id=="battle");
        Check(!timed.Selected && vm.TimedTasks.All(t=>t.Id!="dungeon"), "Unrequested combat");
        timed.Selected = true;
        vm.BattleRounds = 2;
        vm.BattleReward = "double";
        var next = tomorrow.AddDays(28);
        Check(vm.SaveTimer(next.AddMinutes(-5)), "Combat timer save failed");
        vm.BattleReward = "single";
        vm.BattleRounds = 1;
        var run = vm.TakeDue(next);
        Check(run is { Battle: { Rounds: 2, Reward: "double", Maximum: 120 }, Tasks: ["enter","mail","sign","battle"] },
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
        Check(vm.TakeDue(next.AddSeconds(5))==null && vm.TimerDaily && vm.TimerClaims,"Daily draft fired or did not fill");
        Check(vm.DailyConfirmation.Contains("与左侧队列勾选无关") &&
            vm.DailyTimerConfirmation.Contains("领取已达标的当日纪事") &&
            vm.QueueButton.Contains(vm.DailyTasks.Count(t => t.Selected)+" 项"), "Unclear timer or primary queue scope");
        vm.TimerClaims=false;
        Check(vm.DailyTimerConfirmation.Contains("免费领取 · 无") && vm.DailyTimerConfirmation.Contains("行令纪事 · 仅检查"),
            "Check-only daily confirmation implies receipt");
        vm.TimerClaims=true;
        Check(vm.SaveTimer(later.AddMinutes(-2)),"Failed to save daily preset");
        vm.DailyStage="实战锻炼";
        vm.DailyTier=1;
        vm.BattleRounds=8;
        var loaded=vm.TakeDue(later);
        Check(loaded is {DailyStage:"燃烧实验",Battle:{Tier:2,Mode:"party",Rounds:1,Cap:30,Refill:false,Reward:"single"}} &&
            loaded.RunOptions(all) is { ClaimWarrant:true,ClaimLevels:true } && loaded.Tasks.SequenceEqual(vm.DailyBattleQueue) &&
            !(loaded with {DailyStage="永恒与瞬息"}).Valid &&
            !(loaded with {Battle=loaded.Battle with {Refill=true}}).Valid &&
            !(loaded with {Battle=loaded.Battle with {Rounds=2}}).Valid &&
            !(loaded with {Tasks=["enter","battle"]}).Valid,"Daily timer expanded cost or lost target");
        var scheduledRun = new Record("test","device","已完成","03:15",
            loaded!.Tasks.Select(k=>new StepResult(k,k,"已完成","","done")).ToArray(),[],
            loaded.Serial,all,"定时运行",new DailyReceipt(4,4,30));
        vm.FinishTimer(loaded,scheduledRun,"");
        Check(vm.TimerResult.Contains("已完成 · 03:15") && vm.TimerResult.Contains("消耗 30 精力") &&
            vm.TimerScope.Contains("燃烧实验") && !vm.TimerScope.Contains("实战锻炼") &&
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
        Check(pcRun is { Instance:"", Battle:{Rounds:1, Cap:30, Refill:false} } &&
              pcRun.Serial==vm.DeviceAddress && !pcRun.RunOptions(all).ClaimWarrant &&
              vm.TakeDue(pcDue.AddSeconds(1))==null, "PC timer expanded the budget, claimed or repeated");
        Check(!vm.MatchesReplayDevice(retry,target.Serial) &&
              vm.MatchesReplayDevice(legacyRetry with {Serial=vm.DeviceAddress},vm.DeviceAddress),
              "PC retry is not isolated");
        vm.DeviceAddress="pc-cn-abcdef1234567890";
        Check(vm.TakeDue(pcDue.AddDays(7))==null, "PC timer followed a different installation");
        vm.SaveStartup(original);
        vm.DeviceAddress=previousAddress;
        Check(vm.TakeDue(pcDue.AddDays(14))==null,"Android executed a PC schedule");
    }
}
