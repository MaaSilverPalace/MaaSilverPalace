using System.IO;
using System.Text.Json;
using MSA;

internal static class OfflineFarmChecks
{
    private static void Check(bool value,string message)
    {
        if(!value) throw new InvalidOperationException(message);
    }

    internal static void Run(string farms,string plans)
    {
        var vm=new Workspace();
        Check(!vm.Online && vm.PlayerChoice==null && vm.FarmEditable && vm.CanAddStage,
            "Planning should work before choosing or connecting a device.");
        var funds=vm.FarmStages.Single(s=>s.Name=="资金筹集");
        var drill=vm.FarmStages.Single(s=>s.Name=="实战锻炼");
        vm.AddStage(funds);
        vm.AddStage(funds);
        vm.Reserve=30;
        Check(vm.CanImportFarm && vm.Estimate is {Requested:2,Energy:null},
            "An offline estimate was lost or borrowed another device's energy.");
        vm.ImportFarm();
        vm.ConfigureFarm(vm.FarmLines.Single().Goal,1,"party");
        var revision=vm.FarmRevision;
        Check(revision!=null && vm.FarmEnabled && !vm.AllowWeekly,"Import lost the plan or granted weekly spending.");
        vm.Busy=true;
        vm.AddFarm(drill);
        Check(!vm.FarmEditable && !vm.CanAddStage && vm.FarmRevision==revision,"Busy edits changed the plan.");

        var pc=new Workspace();
        pc.SaveStartup(new(Platform:1));
        pc.SetPC("");
        Check(!pc.PcReady && !pc.CanStartBattle && pc.FarmEditable && pc.CanAddStage &&
              pc.FarmRevision==revision && pc.FarmLines is [{Limit:2,Goal:{Name:"资金筹集",Tier:1,Mode:"party"}}] &&
              pc.Estimate.Requested==2 && pc.Reserve==30,"Offline PC editing lost the plan or permitted a run.");
        pc.AddFarm(drill,3);
        pc.AddStage(drill);
        vm.Busy=false;
        vm.Reserve=80;
        Check(vm.Reserve==30 && vm.Estimate.Requested==3 && vm.PlanFeedback.Contains("其他窗口"),
            "A stale workspace replaced the material estimate saved from PC mode.");
        var adb=new Workspace();
        adb.SaveStartup(new(Platform:2));
        Check(adb.FarmEditable && adb.CanAddStage && adb.FarmLines is [{Limit:2},{Limit:3}] &&
              adb.Estimate.Requested==3,"Manual ADB did not share the offline PC edits.");
        adb.ChangeFarm(adb.FarmLines[0].Goal,"mark");
        adb.SaveStartup(new());
        var player=new Player("ld/local/1","测试","1","模拟器",false,"","");
        adb.SetPlayers([player]);
        string[] tasks=["enter","battle"];
        var binding=adb.CaptureRun(tasks);
        Check(binding.Instance==player.Key && binding.Serial==null && binding.FarmRevision==adb.FarmRevision,
            "A cold launch did not capture the local revision.");
        const string target="local-farm-android";
        var result=adb.CompletePlayerConnection(player,target,binding,()=>
        {
            adb.DeviceAddress=target;
            adb.DeviceConnected();
            return Task.FromResult("done");
        }).GetAwaiter().GetResult();
        adb.RefreshActivities();
        var battle=new PracticeSettings(Rounds:8);
        Check(result=="done" && adb.CheckRunBinding(binding,target)==null &&
              adb.SelectBattle(battle,binding).Settings is {Rounds:4} &&
              adb.BattleSequence(8) is ["资金筹集","实战锻炼","实战锻炼","实战锻炼"] && adb.Estimate.Requested==3,
            "The first connection changed the local goals, manual mark or material estimate.");
        var other=new Workspace {DeviceAddress="another-emulator",Online=true};
        Check(other.FarmRevision==binding.FarmRevision && other.FarmLines[0].Done==1,
            "Switching devices lost the current revision or manual mark.");
        other.ChangeFarm(other.FarmLines[1].Goal,"limit",5);
        adb.RefreshActivities();
        Check(adb.SelectBattle(battle,binding) is {Settings:null,Status:"failed",BlocksClose:true} &&
              adb.SelectBattle(battle,binding,single:true) is {Settings:null,Status:"failed",BlocksClose:true},
            "An edit from another device expanded the authorized queue.");
        CheckLegacyPlans(farms,plans,battle);
    }

    private static void CheckLegacyPlans(string farms,string plans,PracticeSettings battle)
    {
        const string local="$local",one="old-android",two="pc-cn-old";
        var farmData=JsonSerializer.Deserialize<Dictionary<string,FarmPlan>>(File.ReadAllText(farms))!;
        var materialData=JsonSerializer.Deserialize<Dictionary<string,DungeonPlan>>(File.ReadAllText(plans))!;
        Check(farmData.Count==1 && farmData.ContainsKey(local) &&
              materialData.Count==1 && materialData.ContainsKey(local),
            "New plans should have exactly one assistant-local key.");
        var oldFarm=farmData[local] with {Revision=Guid.NewGuid(),Enabled=false};
        var oldEstimate=materialData[local] with {Reserve=90};
        farmData[one]=oldFarm;
        materialData[one]=oldEstimate;
        void Save()
        {
            File.WriteAllText(farms,JsonSerializer.Serialize(farmData));
            File.WriteAllText(plans,JsonSerializer.Serialize(materialData));
        }
        Save();
        var shared=new Workspace {Online=true,DeviceAddress=one};
        Check(shared.FarmEnabled && shared.Reserve==30 && shared.LegacyFarmKeys.Length==0 &&
              shared.LegacyMaterialKeys.Length==0,"A matching legacy address overrode a local plan.");

        farmData.Remove(local);
        materialData.Remove(local);
        Save();
        var single=new Workspace();
        Check(single.FarmRevision==oldFarm.Revision.ToString("D") && !single.FarmEnabled && single.Reserve==90,
            "A single legacy plan was inaccessible without its old device.");

        var selected=oldFarm with {Revision=Guid.NewGuid(),Enabled=true};
        farmData[two]=selected;
        materialData[two]=oldEstimate with {Reserve=60};
        Save();
        var multiple=new Workspace {Online=true,DeviceAddress=one};
        var binding=multiple.CaptureRun(["enter","battle"]);
        Check(multiple.LegacyFarmKeys.Order().SequenceEqual(new[]{one,two}) &&
              multiple.LegacyMaterialKeys.Order().SequenceEqual(new[]{one,two}) && !multiple.HasGoals &&
              multiple.EffectiveBattle(battle)==null &&
              multiple.SelectBattle(battle,binding) is {Settings:null,BlocksClose:true},
            "Conflicting legacy plans chose a device or fell back to ordinary combat.");
        farmData[two]=selected=selected with {Revision=Guid.NewGuid()};
        materialData[two]=oldEstimate with {Reserve=70};
        Save();
        multiple.UseLegacyFarm(two);
        multiple.UseLegacyMaterial(two);
        Check(multiple.LegacyFarmKeys.Length==2 && multiple.LegacyMaterialKeys.Length==2 &&
            multiple.PlanFeedback.Contains("其他窗口") && multiple.OptionFeedback.Contains("其他窗口"),
            "Changes to the selected legacy source were not checked.");
        multiple.UseLegacyFarm(two);
        multiple.UseLegacyMaterial(two);
        var restored=new Workspace {Online=true,DeviceAddress=one};
        Check(restored.FarmEnabled && restored.Reserve==70 &&
              restored.SelectBattle(battle,binding) is {Settings:null,BlocksClose:true},
            "The selected legacy plans were lost or an earlier queue became authorized.");
        var saved=JsonSerializer.Deserialize<Dictionary<string,FarmPlan>>(File.ReadAllText(farms))!;
        var estimates=JsonSerializer.Deserialize<Dictionary<string,DungeonPlan>>(File.ReadAllText(plans))!;
        Check(saved.ContainsKey(local) && saved[one].Revision==oldFarm.Revision && saved[two].Revision==selected.Revision &&
              estimates.ContainsKey(local) && estimates[one].Reserve==90 && estimates[two].Reserve==70,
            "Choosing a local plan overwrote an original device's backup.");

        Save();
        var fresh=new Workspace();
        var stage=fresh.FarmStages.Single(s=>s.Name=="实战锻炼");
        fresh.AddFarm(stage,1);
        fresh.AddStage(stage);
        var reopened=new Workspace();
        Check(reopened.FarmLines is [{Goal.Name:"实战锻炼",Limit:1}] && reopened.Estimate.Requested==1 &&
              !reopened.HasLegacyPlans,"Creating a shared plan merged in unselected legacy goals.");
    }
}
