using System.IO;
using System.Text.Json;
using MSA;

internal static class PlanningChecks
{
    private static void Check(bool valid, string reason)
    {
        if (!valid) throw new InvalidOperationException(reason);
    }

    public static void Run(Workspace vm)
    {
        CheckOptions(vm);
        CheckBinding();
        CheckOutcomes();
        CheckSchedule(vm);
    }

    // Run with a fresh MSA_DATA directory. No window, worker or timer is started.
    internal static void CheckSavedQueue()
    {
        const string flag="--run-saved-queue", serial="pc-cn-0123456789abcdef";
        const System.Reflection.BindingFlags stat=System.Reflection.BindingFlags.NonPublic |
                                                  System.Reflection.BindingFlags.Static;
        var entry=typeof(App).Assembly.GetType("MSA.DesktopEntry")!;
        var error=entry.GetMethod("QueueCommandError",stat)!.CreateDelegate<Func<string[],bool,bool,string?>>();
        var take=entry.GetMethod("TakeSavedQueue",stat)!.CreateDelegate<Func<bool>>();
        Check(error([flag],false,false)==null && error(["--pc",flag],false,false)==null &&
              error([flag],true,false)!=null && error([flag],false,true)!=null, "Busy or updating queue command.");
        foreach(var other in new[]{"--after-update","--pc-probe","--apply-update","--smoke",flag,"--unknown"})
            Check(error([flag,other],false,false)!=null,"Unexpected command combination: " + other);
        Check(!take(), "Default invocation requested a queue.");
        entry.GetField("pendingQueue",stat)!.SetValue(null,1);
        Check(take() && !take(), "Queue request survived a second load.");

        var validate=typeof(Workspace).GetMethod("SavedQueueError",System.Reflection.BindingFlags.NonPublic |
            System.Reflection.BindingFlags.Instance)!.CreateDelegate<Func<Workspace,string,string?,string?>>();
        Directory.CreateDirectory(Worker.UserFolder);
        static void Save(string name, object value) =>
            File.WriteAllText(Path.Combine(Worker.UserFolder,name+".json"),JsonSerializer.Serialize(value));
        static Workspace Open() => new() { Online=true, DeviceAddress=serial, GameVersion="PC 国服" };
        Save("startup",new StartupSettings(Platform:1));
        Check(validate(Open(),"done",serial)!=null,"Missing settings accepted defaults.");
        string[] order=["mail","sign","estate","battle","gift","coffee","roam","warrant"];
        var settings=new Settings(true,2,["enter",..order,"resources"], Timing:new(), Options:new Workspace().Options,
            Practice:new(Seconds:300,Rounds:8), TaskOrder:order, Version:1,StabilizerCount:1);
        Save("settings",settings with { Practice=null });
        Check(validate(Open(),"done",serial)!=null,"An invalid saved battle silently dropped from the queue.");
        Save("settings",settings);
        var plan=new FarmPlan(Guid.NewGuid(),true,true,new DateTime(2026,1,1),[new("行装整顿","狼王的狩猎",2,[])]);
        void StorePlan(FarmPlan value) => Save("battle-plans",new Dictionary<string,FarmPlan>{{"$local",value}});
        StorePlan(plan);
        var vm=Open();
        Check(validate(vm,"done",serial)==null && vm.QueueTasks.SequenceEqual(settings.Selected) &&
              vm.EffectiveBattle(vm.NextBattle) is { Rounds:2, Maximum:120, Refill:false },
              "Valid saved PC queue was not restored. " + validate(vm,"done",serial));
        foreach(var status in new[]{"stopped","manual","failed","busy"})
            Check(validate(vm,status,serial)!=null,"An incomplete PC scan armed the queue.");
        Check(validate(vm,"done",null)!=null && validate(vm,"done","pc-cn-other")!=null,"Unmatched device.");
        vm.Busy=true;
        Check(validate(vm,"done",serial)!=null,"Busy workspace was allowed to stop a running task.");
        vm.Busy=false;
        StorePlan(plan with {Revision=Guid.NewGuid()});
        Check(validate(vm,"done",serial)!=null,"A changed battle plan was accepted.");
        StorePlan(plan);
        Save("settings",settings with {CloseAfterRun=true});
        Check(validate(vm,"done",serial)!=null,"A stale queue was accepted.");
        Save("settings",settings);
        Save("startup",new StartupSettings(Platform:0));
        Check(validate(vm,"done",serial)!=null,"Changed platform was ignored.");
        Save("startup",new StartupSettings(Platform:1));
        Save("schedule",new TimerPlan(Guid.NewGuid(),serial,true,4,0,[DayOfWeek.Sunday],[],false,Version:TimerPlan.QueueVersion));
        Check(validate(vm,"done",serial)!=null && !File.Exists(Path.Combine(Worker.UserFolder,"history.json")),
              "The command conflicted with a timer or persisted a phantom run.");
    }

    public static void CheckOutcomes()
    {
        var enter=new TaskRow("enter","进入游戏","");
        var mail=new TaskRow("mail","邮件奖励","");
        var battle=new TaskRow("battle","自动战斗","");
        var exit=new TaskRow("exit","关闭游戏","");
        enter.Set("done");
        exit.Set("done");
        mail.Set("empty");
        battle.Set("quota","已达到计划目标");
        TaskRow[] rows=[enter,mail,battle,exit];
        Check(Record.RunOutcome("done",rows)=="队列结束" &&
              Record.RunOutcome("done",[enter,exit])=="已完成",
              "A mixed queue or a launch-only run reported the wrong outcome.");
        mail.Set("skip","暂未开放");
        Check(Record.RunOutcome("done",rows)=="已跳过" &&
              Record.RunOutcome("partial",rows)=="部分完成" &&
              Record.RunOutcome("manual",rows)=="需确认" &&
              Record.RunOutcome("failed",rows)=="失败" &&
              Record.RunOutcome("stopped",rows)=="已停止",
              "Enter/exit hid skipped tasks or skips overrode a more important result.");
        mail.Set("manual","等待奖励结果");
        battle.Set("running");
        exit.Set("");
        foreach(var row in rows) row.FinishIfPending("manual","请核对精力");
        Check(mail.Detail=="等待奖励结果" && mail.State=="需确认" &&
              battle.Status=="manual" && battle.State=="需确认" && battle.Detail=="请核对精力" &&
              exit.State=="未执行" && Record.RunOutcome("manual",rows)=="需确认",
              "The end event overwrote a terminal row or changed manual review into failure.");
    }

    public static void CheckOptions(Workspace vm)
    {
        Check(new PracticeSettings().Seconds == 300 &&
              JsonSerializer.Deserialize<PracticeSettings>("{}")?.Seconds == 300 &&
              JsonSerializer.Deserialize<PracticeSettings>("{\"seconds\":120}")?.Seconds == 120 &&
              PracticeSettings.Limits.Contains(PracticeSettings.DefaultSeconds),
              "Fresh battles need a full arena clock and saved limits must survive.");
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
        var disabled=all.WithoutClaims().ForRun();
        var legacy=JsonSerializer.Deserialize<TaskOptions>("""{"claim_mail":true,"claim_sign":true,"events":["opening"]}""")!;
        Check(!JsonSerializer.SerializeToElement(all.ForRun()).TryGetProperty("claim_monthly",out _) &&
              !JsonSerializer.SerializeToElement(legacy.ForRun()).TryGetProperty("claim_monthly",out _) &&
              JsonSerializer.SerializeToElement(disabled).GetProperty("claim_monthly").ValueKind==JsonValueKind.False &&
              legacy.WithoutClaims().ForRun().ClaimMonthly==false,
              "Only check-only requests should override the worker's monthly reward default.");
        Check(disabled.SkipWarrantOnly(["enter","warrant"]) &&
              !disabled.SkipWarrantOnly(["enter"]) &&
              !disabled.SkipWarrantOnly(["enter","warrant","resources"]) &&
              !disabled.SkipWarrantOnly(["enter","mail","warrant"]) &&
              !(disabled with {ClaimLevels=true}).SkipWarrantOnly(["enter","warrant"]) &&
              !all.SkipWarrantOnly(["enter","warrant"]),
              "A disabled warrant suppressed an explicit launch, resource check or authorized claim.");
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
        var daily=bothTimer.RunOptions(all);
        var frozen=daily.ForRun();
        daily.WarrantTabs![0]="season";
        Check(JsonSerializer.SerializeToElement(frozen).GetProperty("warrant_tabs")[0].GetString()=="day" &&
            frozen is { ClaimWarrant:true, WarrantTabs:["day"], ClaimLevels:true } &&
            bothTimer.RunOptions(weekOnly).ForRun() is { ClaimWarrant:false, WarrantTabs:[], ClaimLevels:true } &&
            oldTimer.RunOptions(all).ForRun() is {ClaimWarrant:false,WarrantTabs:[]},
            "The request lost its independent legacy warrant scope.");
    }

    public static void CheckBattleProfiles()
    {
        var path = Path.Combine(Worker.UserFolder, "settings.json");
        foreach (var mode in new[] { "basic", "skills", "burst", "adaptive", "party" })
        {
            File.WriteAllText(path, JsonSerializer.Serialize(new { Version=1, Selected=new[] {"enter","battle"},
                Practice=new { mode, reward="single", reserve=30, cap=90 } }));
            var vm = new Workspace();
            var expected = mode is "skills" or "burst" ? "adaptive" : mode;
            var battle = vm.SelectBattle(vm.NextBattle, vm.CaptureRun(["enter","battle"])).Settings!;
            var stage = new FarmGoal("日常筹备", "实战锻炼", 3, [], 2, mode);
            Check(stage.Apply(battle with {Mode="party"}) == (battle with {Tier=2}),
                $"Per-stage {mode} did not override the default without expanding the budget.");
            var payload = JsonSerializer.SerializeToElement(new { battle, intent=battle.FightIntent });
            var sent = payload.GetProperty("battle");
            Check(sent.GetProperty("mode").GetString()==expected && sent.GetProperty("reward").GetString()=="single" &&
                payload.GetProperty("intent").GetString()=="fight_single" && !sent.GetProperty("refill").GetBoolean() &&
                battle is { Reserve:30, Cap:90, Rounds:3 } && vm.AutoSwitch==(mode=="party"),
                $"Saved {mode} changed the selected strategy, claim or budget.");
        }
        foreach (var data in new[] { "{}", """{"Selected":[],"Practice":{"refill":true}}""",
            """{"Selected":[],"StabilizerMode":1}""", """{"Selected":[],"StabilizerMode":1,"StabilizerCount":0}""",
            """{"Selected":[],"StabilizerMode":1,"StabilizerCount":100}""" })
        {
            File.WriteAllText(path, data);
            var vm = new Workspace();
            Check(vm.NextBattle is { Mode:"adaptive", Refill:false, FightIntent:"fight_auto" } &&
                vm.SingleBattle is { Refill:false, Reward:"single", Cap:30, Rounds:1 } && !vm.AllowWeekly,
                "A reset or malformed profile granted refill or weekly permission.");
        }
        foreach (var (mode,limit,intent) in new[] { (1,2,"fight_auto_refill_2"), (2,-1,"fight_auto_refill_all") })
        {
            File.WriteAllText(path, JsonSerializer.Serialize(new Settings(false,2,[],StabilizerMode:mode,StabilizerCount:2)));
            var vm = new Workspace();
            Check(vm.NextBattle.Refill && vm.NextBattle.RefillLimit==limit && vm.NextBattle.FightIntent==intent &&
                vm.SingleBattle is { Refill:true, Rounds:1, Cap:30 } && vm.SingleBattle.RefillLimit==limit,
                "An explicit refill limit changed on reload.");
        }
    }

    public static void CheckSharedTimer()
    {
        const string serial="pc-cn-0000000000000000";
        static Workspace Open() => new() {Online=true, DeviceAddress=serial};
        var old=Open();
        old.SaveStartup(old.Startup with {Platform=1});
        // A reopened window computes the next daily slot from the real clock.
        var now=DateTime.Now;
        var due=now.Date.AddMinutes((int)now.TimeOfDay.TotalMinutes+5);
        old.Hour=due.Hour;
        old.Minute=due.Minute;
        old.TimerEnabled=true;
        foreach(var day in old.Days) day.Selected=true;
        foreach(var row in old.QueueRows) row.Selected=row.Id!="exit";
        old.StabilizerMode=0;
        old.BattleCapIndex=12;
        old.CoffeeReserve=100;
        Check(old.SaveTimer(now),old.TimerInfo);
        var latest=Open();
        latest.BattleCapIndex=3;
        latest.Tasks.Single(t=>t.Id=="gift").Selected=false;
        Check(old.TakeDue(due)==null && !old.SaveSettings() &&
              latest.TakeDue(due) is {Battle.Maximum:30} run && !run.Tasks.Contains("gift") &&
              Open().TakeDue(due)==null, "An older window claimed the slot or restored the larger spending limit.");
        var stale=Open();
        latest.CoffeeReserve=200;
        stale.CoffeeReserve=40;
        stale.GiftCount=1;
        var next=due.AddDays(1);
        Check(stale.TakeDue(next)==null && Open() is {CoffeeReserve:200,GiftCount:1} &&
              latest.TakeDue(next)!=null, "An unrelated gift edit replaced a newer reserve, or stale coffee settings ran.");
        latest.Tasks.Single(t=>t.Id=="gift").Selected=true;
        var beforeGift=Open();
        var current=Open();
        Check(beforeGift.TakeDue(next)==null && current.TakeDue(next)==null,"A reopened timer repeated the prior slot.");
        current.GiftRecipient="红蔷薇";
        next=next.AddDays(1);
        Check(beforeGift.TakeDue(next)==null && current.TakeDue(next) is {Tasks.Length:10} &&
              current.TakeDue(next.AddSeconds(2))==null, "A stale recipient ran or blocked the current queue.");
        var appearance=Open();
        appearance.SidebarCollapsed=!appearance.SidebarCollapsed;
        appearance.Animations=!appearance.Animations;
        appearance.ShowDebugTools=!appearance.ShowDebugTools;
        next=next.AddDays(1);
        Check(appearance.SaveSettings() && current.TakeDue(next)!=null,"UI preferences blocked a current queue.");
        var failed=Open();
        var valid=Open();
        Check(failed.TakeDue(next)==null && valid.TakeDue(next)==null,"A prior slot ran twice.");
        next=next.AddDays(1);
        using (File.Open(Path.Combine(Worker.UserFolder,"schedule.lock"),FileMode.Open,FileAccess.ReadWrite,FileShare.None))
        {
            failed.BattleCapIndex=12;
            failed.CoffeeReserve=0;
            Check(!failed.SaveSettings() && failed.CoffeeReserve==200 && valid.TakeDue(next)==null,
                "A denied save changed resource settings or bypassed the reservation lock.");
        }
        Check(failed.TakeDue(next)==null && valid.TakeDue(next.AddSeconds(1)) is {Battle.Maximum:30},
            "An unsaved cap ran or a transient lock consumed the slot.");
        failed.Online=false;
        failed.CoffeeReserve=20;
        var draft=Open();
        draft.Online=false;
        draft.CoffeeReserve=40;
        failed.DeviceConnected();
        Check(failed.CoffeeReserve==200 && Open().CoffeeReserve==200,"An obsolete offline draft was applied.");
        draft.DeviceConnected();
        Check(Open().CoffeeReserve==40,"The current draft was lost.");
    }

    public static void CheckLegacyPreview()
    {
        var baseline=new Workspace();
        var serial=baseline.IsPc ? "pc-cn-0123456789abcdef" : "legacy-device";
        var due=DateTime.Today.AddDays(1).AddHours(10);
        var legacy=new TimerPlan(Guid.NewGuid(),serial,true,10,0,[due.DayOfWeek],
            ["enter","warrant"],true,Version:2,WarrantClaims:["day"]);
        var settings=new Settings(true,2,["enter","warrant","gift","battle"],
            Options:baseline.AllWarrantRewards,Practice:baseline.SingleBattle,CloseAfterRun:true);
        var store=Worker.UserFolder;
        File.WriteAllText(Path.Combine(store,"schedule.json"),JsonSerializer.Serialize(legacy));
        File.WriteAllText(Path.Combine(store,"settings.json"),JsonSerializer.Serialize(settings));
        var vm=new Workspace {Online=true,DeviceAddress=serial};
        Check(vm.Days.Count(day=>day.Selected)==1 && vm.TimerQueuePreview.Contains("每日纪事") &&
            vm.TimerScope.Contains("每日纪事") && !vm.TimerQueuePreview.Contains("等级奖励") &&
            !vm.TimerQueuePreview.Contains("每周") && !vm.TimerQueuePreview.Contains("本期") &&
            !vm.TimerQueuePreview.Contains("赠礼") && !vm.TimerQueuePreview.Contains("关闭游戏") &&
            !vm.ShowTimerBattle && vm.TimerBattleHint=="","An old day-only schedule advertised the current queue.");
        var active=vm.TimerDetails;
        vm.Minute++;
        Check(vm.ShowTimerBattle && vm.TimerQueuePreview.Contains("赠礼") &&
            vm.TimerQueuePreview.Contains("关闭游戏") && vm.TimerDetails==active && vm.TimerQueueHint.Contains("保存后"),
            "Editing a timer did not distinguish the new draft from the active legacy scope.");
        vm.Minute--;
        Check(!vm.ShowTimerBattle && vm.TimerQueuePreview.Contains("每日纪事"),"Restoring the old time kept the draft preview.");
        vm.Days.First(day=>!day.Selected).Selected=true;
        var run=vm.TakeDue(due);
        Check(vm.ShowTimerBattle && run is {Tasks:["enter","warrant"],Battle:null,CloseAfterRun:false,
            Options:{WarrantTabs:["day"],ClaimLevels:false}} && run.Plan.After(due)==due.AddDays(7),
            "An unsaved weekday edit changed the active legacy timer or its claim permissions.");
        var skipped=new Record("test","device","已完成","00:00",[
            new("enter","进入游戏","未执行","","skip"),new("warrant","侦探行令","已跳过","未开启行令领取","quota")
        ],[],serial,run!.Options,run.Source);
        vm.FinishTimer(run,skipped,"任务已结束");
        Check(!vm.TimerResult.Contains("任务已结束") && vm.TimerResult.Contains("已跳过") && vm.TimerResult.Contains("完成 0 项，跳过 1 项") &&
            vm.TimerResult.Contains("未开启行令领取"),"The timer reported successful entry as completed work.");
        var early=vm.TakeDue(due.AddDays(7))!;
        var failed=skipped with {Outcome="失败",Steps=[
            new("enter","进入游戏","未执行","","skip"),new("warrant","侦探行令","未执行","","skip")]};
        vm.FinishTimer(early,failed,"绑定设备不匹配");
        Check(vm.TimerResult.Contains("绑定设备不匹配") && !vm.TimerResult.Contains("进入游戏"),
            "A failure before the first task was lost or incorrectly blamed on game startup.");
        var preSkipped=skipped with {Outcome="失败"};
        vm.FinishTimer(vm.TakeDue(due.AddDays(14))!,preSkipped,"绑定设备不匹配");
        Check(vm.TimerResult.Contains("绑定设备不匹配") && vm.TimerResult.Contains("未开启行令领取"),
            "A locally skipped task hid the failure before the worker started.");
        vm.FinishTimer(vm.TakeDue(due.AddDays(21))!,preSkipped,"未开启行令领取");
        Check(vm.TimerResult.Split("未开启行令领取").Length==2,"Duplicate failure detail.");

        var oldBattle=legacy with {Revision=Guid.NewGuid(),Tasks=["enter","warrant","battle"],Battle=baseline.SingleBattle};
        File.WriteAllText(Path.Combine(store,"schedule.json"),JsonSerializer.Serialize(oldBattle));
        File.WriteAllText(Path.Combine(store,"settings.json"),JsonSerializer.Serialize(settings with {Selected=["enter","warrant"]}));
        var combat=new Workspace {Online=true,DeviceAddress=serial};
        Check(!combat.BattleTask.Selected && combat.ShowTimerBattle &&
            combat.TimerBattleHint.Contains(oldBattle.Battle!.Budget) && combat.TimerQueuePreview.Contains("自动战斗"),
            "An authorized legacy battle disappeared when the new queue disabled combat.");
        var battleRun=combat.TakeDue(due)!;
        var partial=skipped with {Outcome="部分完成",Steps=[
            new("enter","进入游戏","已完成","","done"),new("warrant","侦探行令","已检查","","done"),
            new("battle","自动战斗","已跳过","战斗设置无效","skip")]};
        combat.FinishTimer(battleRun,partial,"");
        Check(combat.TimerResult.Contains("部分完成") && combat.TimerResult.Contains("完成 1 项，跳过 1 项") &&
            combat.TimerResult.Contains("战斗设置无效"),"A partial result was lost in the saved timer summary.");
    }

    private static void CheckSchedule(Workspace vm)
    {
        var all=vm.Options with {ClaimWarrant=true, ClaimLevels=true, WarrantTabs=["day","week","season"]};
        var oldTimer=new TimerPlan(Guid.NewGuid(),"device",true,9,0,[DayOfWeek.Wednesday],["enter","warrant"],true);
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

    public static void CheckBinding()
    {
        var player=new Player("ld/fixture/cold","测试","1","冷启动",false,"","");
        var cold=new Workspace();
        var initial=cold.Startup;
        try
        {
            cold.SaveStartup(new(Instance:player.Key));
            cold.SetPlayers([player]);
            cold.CoffeeReserve=40;
            cold.GiftCount=2;
            cold.GiftRarity="gold";
            cold.GiftRecipient="红蔷薇";
            string[] tasks=["enter","gift","coffee","battle"];
            var draft=cold.CaptureRun(tasks);
            const string address="cold-address";
            Check(draft.Serial==null && draft.Instance==player.Key,"First launch inherited a stale address.");
            int reads=0;
            Task<string> ReadDevice()
            {
                reads++;
                cold.DeviceAddress=address;
                cold.DeviceConnected();
                return Task.FromResult("done");
            }
            cold.Records.Insert(0,new("","","","",[],[],address,Instance:"ld/fixture/other"));
            cold.Records.Insert(0,new("","","","",[],[],"stale-address",Instance:player.Key));
            string[][] selections=[tasks, ["enter","mail"], []];
            foreach(var selection in selections)
            {
                var retry=cold.CaptureRun(selection);
                Check(retry.Serial==null && cold.CheckRunBinding(retry,address)==null,
                    "Old run records pinned the selected instance or blocked a recycled port.");
            }
            Check(cold.CheckRunBinding(cold.CaptureRun(tasks,"scheduled-address"),address)!=null,
                "A scheduled run ignored its explicit device.");
            cold.SetPlayers([player,player with {Key="ld/fixture/other",Running=true,Serial=address}]);
            try
            {
                cold.CompletePlayerConnection(player,address,draft,ReadDevice).GetAwaiter().GetResult();
                throw new InvalidOperationException("A live port conflict was ignored.");
            }
            catch(InvalidDataException ex) when(ex.Message.Contains("其他实例")) { }
            Check(reads==0 && !cold.Online && cold.Startup.LastSerial=="" && cold.CoffeeReserve==40 &&
                cold.GiftCount==2 && cold.GiftRecipient=="红蔷薇","A conflicting boot consumed offline drafts.");
            cold.SetPlayers([player]);
            Check(cold.CompletePlayerConnection(player,address,draft,ReadDevice).GetAwaiter().GetResult()=="done" &&
                reads==1 && cold.Startup.LastSerial==address,"First authorized boot did not bind exactly once.");
            Check(cold.CheckRunBinding(draft,address)==null && cold.CoffeeReserve==40 &&
                cold.GiftCount==2 && cold.GiftRarity=="gold" && cold.GiftRecipient=="红蔷薇",
                "The selected instance's first offline draft was not applied.");
            Check(new Workspace {Online=true,DeviceAddress=address}.GiftRarity=="gold",
                "The saved gold preference was not restored.");
            cold.GiftRarity="favorite";
            var gift=cold.CaptureRun(["gift"]);
            Check(cold.CheckRunBinding(draft,address)?.Contains("赠礼")==true &&
                JsonSerializer.SerializeToElement(draft.Activities["gift"]).GetProperty("rarity").GetString()=="gold" &&
                JsonSerializer.SerializeToElement(gift.Activities["gift"]).GetProperty("rarity").GetString()=="favorite" &&
                new Workspace {Online=true,DeviceAddress=address}.GiftRarity=="favorite",
                "Changing the gift priority must persist and require a fresh queue snapshot.");
            cold.Records.Insert(0,new("","","","",[],[],address,Instance:"ld/fixture/other"));
            cold.SaveStartup(cold.Startup with {LastSerial=""});
            cold.Online=false;
            Check(cold.CheckRunBinding(cold.CaptureRun(["enter","mail"]),address)==null &&
                cold.CaptureRun(tasks).Serial==null,
                "Clearing the live binding restored an address from run history.");
            Check(cold.CompletePlayerConnection(player,address,null,ReadDevice).GetAwaiter().GetResult()=="done" &&
                cold.CheckRunBinding(cold.CaptureRun(["enter","mail"]),address)==null &&
                cold.CheckRunBinding(cold.CaptureRun([]),address)==null,
                "An explicit connection could not supersede stale history for free tasks.");
            cold.Online=false;
            cold.SetPlayers([player]);
            var bound=cold.CaptureRun(tasks);
            Check(bound.Serial==address && cold.CheckRunBinding(bound,"changed")!=null &&
                cold.CaptureRun(["enter"]).Serial==null,"A spending queue did not pin its original serial.");
            cold.SetPlayers([player with {Serial="changed"}]);
            Check(cold.CaptureRun(tasks).Serial==address && cold.CoffeeReserve==40,
                "A port hint replaced the saved identity.");
            cold.SetPlayers([player, player with {Key="ld/fixture/other",Running=true,Serial=address}]);
            Check(cold.CheckRunBinding(bound,address)!=null &&
                cold.CheckRunBinding(cold.CaptureRun(["enter","mail"]),address)!=null,
                "An explicit rebind ignored another running instance on the same port.");
            cold.SetPlayers([player]);
            cold.Online=true;
            cold.CoffeeReserve=10;
            Check(cold.CheckRunBinding(bound,address)?.Contains("咖啡")==true &&
                JsonSerializer.SerializeToElement(bound.Activities["coffee"]).GetProperty("reserve").GetInt32()==40,
                "A changed reserve silently replaced the authorized amount.");
        }
        finally { cold.SaveStartup(initial); }
    }
}
