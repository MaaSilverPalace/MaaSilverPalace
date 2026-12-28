using System.IO;
using System.Text.Json;
using MSA;

internal static class FarmChecks
{
    internal static void Run(string store)
    {
        // Each scenario starts with its own empty assistant-wide plan.
        var farms=Path.Combine(store,"battle-plans.json");
        var plans=Path.Combine(store,"plans.json");
        var startup=Path.Combine(store,"startup.json");
        var backup=new[]{farms,plans,startup}.ToDictionary(path=>path,
            path=>File.Exists(path) ? File.ReadAllBytes(path) : null);
        void ResetPlans()
        {
            File.WriteAllText(farms,"{}");
            File.WriteAllText(plans,"{}");
            File.WriteAllText(startup,JsonSerializer.Serialize(new StartupSettings()));
        }
        try
        {
            ResetPlans();
            OfflineFarmChecks.Run(farms,plans);
            ResetPlans();
            CheckQuotas(store,farms);
        }
        finally
        {
            foreach(var (path,bytes) in backup)
                if(bytes!=null) File.WriteAllBytes(path,bytes); else File.Delete(path);
        }
    }

    private static void CheckQuotas(string store,string path)
    {
        static void Check(bool value,string message)
        {
            if(!value) throw new InvalidOperationException(message);
        }

        const string serial="test-farm";
        static Workspace Fresh() => new() { DeviceAddress=serial,Online=true };
        var state=Fresh();
        var drill=state.FarmStages.Single(s=>s.Name=="实战锻炼");
        var manual=state.FarmStages.Single(s=>s.Name=="资金筹集");
        var verifiedPc=new FarmGoal("手法积累","凶手的执意",1,[]);
        var gravity=new FarmGoal("潜质探索","重力实验",1,[]);
        static FarmLine Line(FarmGoal goal,bool pc) => new(goal,0,0,1,_=>{},pc);
        Check(Line(verifiedPc,true).Status=="自动" && Line(verifiedPc,false).Status=="待验证" &&
              Line(gravity,true).Status=="自动" && Line(gravity,false).Status=="待验证" &&
              Line(new("行装整顿","逃犯的计谋",1,[]),true).Status=="自动" &&
              Line(new("行装整顿","逃犯的计谋",1,[]),false).Status=="待验证" &&
              Line(new("日常筹备","资金筹集",1,[]),true).Status=="自动" &&
              Line(new("手法积累","亡者的谕示",1,[]),true).Status=="自动" &&
              Line(new("潜质探索","腐化实验",1,[]),true).Hint.Contains("已核实选关和地图") &&
              state.FarmStages.Count(s=>FarmLine.VerifiedRoute(s.Name,true))==20 &&
              state.FarmStages.Count(s=>FarmLine.VerifiedRoute(s.Name,false))==2 &&
              Line(new("重案回顾","永恒与瞬息",1,[]),true).Status=="周本",
              "Keep PC catalogue verification separate from automatic routes, Android and weekly stages.");
        var imported=new Workspace { Online=true, DeviceAddress="import-stage" };
        imported.AddStage(drill);
        imported.AddStage(drill);
        imported.AddStage(manual);
        imported.AddFarm(manual,4);
        imported.ImportFarm();
        Check(imported.FarmLines is [{Limit:4},{Limit:2}] && !imported.CanImportFarm,
            "Import overwrote a goal or lost the requested number of runs.");
        File.WriteAllText(path,"{}");
        var timer=new PracticeSettings(Rounds:8,Tier:2);
        var smart=new Workspace { DeviceAddress="auto-energy",Online=true,
            BattleReward="auto",BattleCapIndex=0,BattleReserve=0 };
        smart.AddFarm(smart.FarmStages.Single(s=>s.Name=="英雄的道路"),10);
        smart.ChangeFarm(smart.FarmLines[0].Goal,"mark");
        var auto=smart.EffectiveBattle(smart.NextBattle)!;
        var run=smart.BattleRunSummary(auto);
        Check(smart.FarmMessage(auto)=="刷本计划 · 手动记录 1 局 · 本次计划 9 局" &&
            smart.ForecastCount=="按精力" && !smart.FarmSummary.Contains("≤") &&
            run.Contains("智能清体力") && !run.Contains("局以内") && !run.Contains("×") &&
            !smart.TimerBattleHint.Contains("局以内"), "Auto mode advertised a fixed run count. "+run);
        Check(Workspace.Forecast(auto,240) is { Runs:4, Doubles:4, Left:0 } &&
            Workspace.Forecast(auto,155) is { Runs:3, Doubles:2, Singles:1, Left:5 } &&
            Workspace.Forecast(auto,29) is { Runs:0, Left:29 }, "Auto mode did not clear usable energy.");
        var fixedRate=smart.EffectiveBattle(auto with { Reward="single" })!;
        Check(smart.BattleRunSummary(fixedRate).Contains("英雄的道路 × 8") &&
            fixedRate.LimitsSummary.Contains("8 局以内"), "Single-rate preview lost its limit.");
        File.WriteAllText(path,"{}");
        Check(!state.FarmInEffect && state.EffectiveBattle(timer)==timer,"Old settings should not create a plan.");
        state.AddFarm(drill,4);
        state.AddFarm(manual,3);
        state.AddFarm(drill,1);
        Check(state.FarmLines is [{Limit:4},{Limit:3}] && state.FarmEnabled,"Initial goals not persisted.");
        var stale=Fresh();
        state.ChangeFarm(state.FarmLines[1].Goal,"up");
        stale.FarmEnabled=false;
        Check(stale.FarmEnabled && stale.OptionFeedback.Contains("其他窗口"),"Stale write changed a plan.");
        Check(state.EffectiveBattle(timer)?.Rounds==7 && state.BattleName=="资金筹集" &&
            state.BattleSequence(4) is ["资金筹集","资金筹集","资金筹集","实战锻炼"],"Wrong dungeon authorized.");
        state.ChangeFarm(state.FarmLines[0].Goal,"limit",1);
        state.ChangeFarm(state.FarmLines[0].Goal,"mark");
        Check(state.EffectiveBattle(timer)==(timer with {Rounds=4}),"Manual record did not advance to drill.");
        state.ChangeFarm(state.FarmLines[0].Goal,"undo");
        Check(state.EffectiveBattle(timer)?.Rounds==5 && state.BattleName=="资金筹集","Undo did not restore outstanding goal.");
        state.ChangeFarm(state.FarmLines[0].Goal,"down");
        Check(state.BattleSequence(5)[4]=="资金筹集","New order lost.");
        var rev=state.FarmRevision;
        state.ConfigureFarm(state.FarmLines[0].Goal,7,"party");
        state.ConfigureFarm(state.FarmLines[0].Goal,1,"lesson");
        Check(state.FarmRevision==rev,"Invalid rules persisted.");
        state.ConfigureFarm(state.FarmLines[0].Goal,0,"party");
        state.ConfigureFarm(state.FarmLines[1].Goal,1,null);
        state=Fresh();
        var summary=state.BattleRunSummary(state.EffectiveBattle(timer)!);
        Check(state.FarmRevision!=rev && state.NextTier=="最高已解锁" &&
            summary.Contains("实战锻炼（最高已解锁 · 多角色轮换）") &&
            summary.Contains("资金筹集（一阶）") && summary.Contains("最多 240 精力"),
            "Incorrect per-stage run summary or limit. "+summary);
        state.ConfigureFarm(state.FarmLines[0].Goal,null,null);
        Check(!Fresh().FarmLines[0].Custom && state.FarmLines[1].Goal.Tier==1,"Reset leaked to another dungeon.");
        state.ChangeFarm(state.FarmLines[1].Goal,"remove");
        var saved=File.ReadAllBytes(path);
        File.WriteAllText(path,"{}");
        var weekly=new Workspace { DeviceAddress="test-weekly",Online=true };
        weekly.AddFarm(weekly.FarmStages.Single(s=>s.Name=="告别与焚毁"));
        weekly.AddFarm(drill);
        Check(!weekly.AllowWeekly && weekly.EffectiveBattle(timer)==null &&
            weekly.EffectiveBattle(weekly.NextBattle)==null && weekly.FarmSummary.Contains("周奖励"),"Adding a goal granted weekly rewards.");
        string[] queue=["enter","mail","battle"];
        var beforeGrant=weekly.CaptureRun(queue);
        Check(weekly.SelectBattle(timer,beforeGrant) is {Status:"skip",BlocksClose:true},
            "Missing weekly permission looked like a completed quota.");
        weekly.AllowWeekly=true;
        Check(weekly.SelectBattle(timer,beforeGrant) is {Status:"failed",Settings:null},
            "A weekly grant during startup expanded the captured plan.");
        weekly=Fresh();
        Check(weekly.AllowWeekly && weekly.EffectiveBattle(timer) is { WeeklyRounds:1 },
            "The shared weekly permission was lost when changing devices.");
        var mixed=weekly.EffectiveBattle(timer with { Reward="single",Mode="party",Refill=true })!;
        Check(mixed is {Rounds:2,WeeklyRounds:1,Maximum:90,Cost:60,Valid:true} &&
            Workspace.Forecast(mixed,90,weekly.BattleSequence(2)) is { Runs:2, Weekly:1,Singles:1, Left:0 } &&
            Workspace.Forecast(mixed,25,weekly.BattleSequence(2)) is { Runs:1,Restored:60 },"Invalid weekly budget.");
        weekly.ChangeFarm(weekly.FarmLines[0].Goal,"down");
        Check(weekly.EffectiveBattle(timer) is {Rounds:2,WeeklyRounds:1},
            "Scheduled battle omitted an enabled weekly stage.");
        weekly.AllowWeekly=false;
        Check(weekly.EffectiveBattle(timer) is {Rounds:1,WeeklyRounds:0},"Disabled weekly goal changed the order.");
        weekly.AllowWeekly=true;
        weekly.ChangeFarm(weekly.FarmLines[1].Goal,"remove");
        weekly.AddFarm(weekly.FarmStages.Single(s=>s.Name=="永恒与瞬息"));
        Check(!weekly.AllowWeekly,"Removing the weekly goal must revoke its setting.");
        File.WriteAllBytes(path,saved);
        var log=Path.Combine(store,"actions.jsonl");
        var backup=File.ReadAllBytes(log);
        try
        {
            void Append(string id, string device,bool clear,string mode="single")
            {
                var entry=new ActivityEntry("battle",id,device,DateTime.Now.AddSeconds(-1),"complete",
                    new("battle","实战锻炼·二阶",""),"核对余额",
                    JsonSerializer.SerializeToElement(new {item="实战锻炼·二阶",have="180/240",cost=mode=="single"?30:60}),
                    JsonSerializer.SerializeToElement(new {have="120/240"}),null,null,
                    Loot:new(){{"盎司",2300}},Matched:clear,Receipt:clear,Claim:clear ? mode : null);
                File.AppendAllText(log, JsonSerializer.Serialize(entry)+Environment.NewLine);
            }
            var beforeRun=Fresh().CaptureRun(queue);
            Append("double",serial,true,"double");
            Append("double",serial,true,"double");
            Append("single",serial,true);
            Append("lost",serial,false);
            Append("different","another",true);
            state=Fresh();
            Check(state.SelectBattle(timer,beforeRun).Settings?.Rounds==4,
                "Past victories reduced the next scheduled run.");
            Check(state.SelectBattle(timer with {Reserve=240},beforeRun) is {Status:"skip",BlocksClose:true},
                "An invalid budget was reported as full quota.");
            Check(state.FarmLines[0] is { Done:0, Left:4, CanUndo:false },"Run history changed the local plan.");
            Check(state.ResourceHint.Contains("2 局 · 消耗 90 精力") &&
                state.DailyLoot?.Contains(4600.ToString("N0"))==true,"Daily spending must count each verified payout once.");
            Check(state.EffectiveBattle(timer) is {Rounds:4,Maximum:240,Tier:2},"Saved plan lost across restart.");
            Check(state.EffectiveBattle(timer with {Rounds=1})?.Rounds==1,"Plan expanded per-run cap.");
            state.ChangeFarm(state.FarmLines[0].Goal,"mark");
            Check(state.EffectiveBattle(timer)?.Rounds==3 && Fresh().FarmLines[0].Done==1,"Lost manual record after restart.");
            state.DeviceAddress="another";
            Check(state.FarmLines is [{Limit:4,Done:1,Left:3,CanUndo:true}],
                "A shared manual mark was lost or automatic wins crossed devices.");
            state.DeviceAddress=serial;
            state.CheckCalendar(DateTime.Now.AddDays(1));
            Check(state.DailyLoot==null,"Daily loot shown on another day.");
            Check(state.FarmLines[0].Done==0 && state.EffectiveBattle(timer)?.Rounds==4,"Daily reset failed.");
            state.FarmPeriod=1;
            Check(state.FarmLines[0].Done==1 && Fresh().FarmPeriod==1,"Cumulative mode lost progress.");
            state.CheckCalendar(DateTime.Now);
            for(int i=0;i<3;i++) state.ChangeFarm(state.FarmLines[0].Goal,"mark");
            Check(state.EffectiveBattle(timer)==null && !state.CanStartBattle,"Exceeded quota.");
            var satisfied=state.SelectBattle(timer,state.CaptureRun(queue));
            Check(satisfied is {Settings:null,Status:"quota",BlocksClose:false} && satisfied.Outcome("done")=="done",
                "Finished quota prevented a normal queue completion.");
            state.RestartFarm();
            Check(Fresh().FarmLines[0].Done==0 && state.ResourceRows.Length>0,"Reset removed resource history or retained old wins.");
            var resultSettled=new ActivityEntry("battle","result-only",serial,DateTime.Now.AddSeconds(1),"complete",
                new("battle","实战锻炼·一阶",""),"历练成功",JsonSerializer.SerializeToElement(new {item="实战锻炼·一阶",have="120/240",cost=30}),
                JsonSerializer.SerializeToElement<object?>(null),null,null,Loot:new(){{"盎司",1200}},Matched:false,Receipt:true,Claim:"single",Settlement:"result");
            var failedAttempt=new ActivityEntry("battle","failed-attempt",serial,DateTime.Now.AddSeconds(1),"failed",
                new("battle","实战锻炼·一阶",""),"上次操作未完成，未计入收益",JsonSerializer.SerializeToElement(new {item="实战锻炼·一阶",have="90/240",cost=30}),
                JsonSerializer.SerializeToElement<object?>(null),null,null,Matched:false,Receipt:false,Claim:"single");
            File.AppendAllText(log,JsonSerializer.Serialize(resultSettled)+Environment.NewLine);
            File.AppendAllText(log,JsonSerializer.Serialize(failedAttempt)+Environment.NewLine);
            var afterResult=Fresh();
            Check(resultSettled.Completed && afterResult.ResourceRows.Any(row=>row.ActionId=="result-only") &&
                afterResult.FarmLines[0].Done==0 && afterResult.EffectiveBattle(timer)?.Rounds==4,
                "Result-settled battle should count as verified and failed attempts must not block farming.");
            var pending=new ActivityEntry("battle","uncertain",serial,DateTime.Now.AddSeconds(2),"complete",
                new("battle","实战锻炼·一阶",""),"结算未知",JsonSerializer.SerializeToElement(new {cost=30}),
                JsonSerializer.SerializeToElement(new {have="39/240"}),null,null,Claim:"single");
            File.AppendAllText(log,JsonSerializer.Serialize(pending)+Environment.NewLine);
            var withoutReceipt=Fresh();
            Check(withoutReceipt.EffectiveBattle(timer)!=null && withoutReceipt.FarmLines[0].Done==0,
                "A missing receipt must neither block the plan nor grant a win.");
            state.DeviceAddress="unrelated";
            Check(state.FarmEnabled && state.FarmLines is [{Limit:4,Done:0}],
                "Changing devices should preserve the same plan.");
            File.WriteAllText(path,"{");
            Check(Fresh().EffectiveBattle(timer)==null,"Broken file granted permission to spend.");
            var broken=Fresh().SelectBattle(timer,beforeRun);
            Check(broken is {Settings:null,Status:"failed",BlocksClose:true} && broken.Outcome("done")=="partial" &&
                broken.Outcome("stopped")=="stopped" && broken.Message.Contains("读取失败"),
                "A broken plan enabled shutdown after only mail completed.");
            File.WriteAllBytes(path,saved);
            File.WriteAllBytes(log,backup);
            File.AppendAllText(log,"{"+Environment.NewLine+"{}"+Environment.NewLine);
            Append("valid-after-damage",serial,true);
            File.AppendAllText(log,"{");
            var partial=Fresh();
            Check(partial.FarmEditable && partial.CanStartBattle && partial.FarmLines[0].Done==0 &&
                partial.ResourceRows.Any(row=>row.ActionId=="valid-after-damage") &&
                partial.SelectBattle(timer,beforeRun).Settings?.Rounds==4 &&
                partial.SelectBattle(timer,beforeRun,single:true).Settings!=null,
                "Broken history blocked a run or dropped a valid receipt.");
            File.WriteAllText(path,"{}");
            var noPlan=Fresh();
            Check(!noPlan.FarmInEffect && noPlan.FarmEditable && noPlan.CanStartBattle &&
                noPlan.SelectBattle(timer,noPlan.CaptureRun(queue)).Settings==timer,
                "A truncated history entry blocked a standalone drill.");
        }
        finally
        {
            File.WriteAllBytes(log,backup);
            File.WriteAllBytes(path,saved);
        }
    }
}
