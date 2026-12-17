using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;

namespace MSA;

public partial class FarmPlanner : UserControl
{
    public FarmPlanner() => InitializeComponent();
    private Workspace Model => (Workspace)DataContext;
    private static ContextMenu Menu(object sender) =>
        new(){PlacementTarget=(Button)sender,Placement=PlacementMode.Bottom,
            FontFamily=(System.Windows.Media.FontFamily)((Button)sender).FindResource("UI"),
            FontSize=14,FontWeight=FontWeights.Normal};
    private static MenuItem Option(string label,bool enabled,Action action)
    {
        var item=new MenuItem{Header=label,IsEnabled=enabled};
        item.Click+=(_,_)=>action();
        return item;
    }
    private void Add(object sender,RoutedEventArgs e)
    {
        var menu=Menu(sender);
        foreach(var category in Model.FarmStages.GroupBy(s=>s.Category))
        {
            var group=new MenuItem{ Header=category.Key };
            foreach(var stage in category)
            {
                bool exists=Model.FarmLines.Any(row=>row.Goal.Matches(stage));
                string label=exists ? "已添加" : stage.Category=="重案回顾" ? "60 精力 · 周本" :
                    stage.Name is "实战锻炼" or "燃烧实验" ? "30 精力" : "30 精力 · 试跑";
                var item=Option($"{stage.Name}    ·    {label}",!exists,()=>Model.AddFarm(stage));
                item.ToolTip=stage.Material;
                group.Items.Add(item);
            }
            menu.Items.Add(group);
        }
        menu.IsOpen=true;
    }

    private void AddDrill(object sender,RoutedEventArgs e) =>
        Model.AddFarm(Model.FarmStages.Single(s=>s.Name=="实战锻炼"));

    public static ActionDialog RemoveDialog(FarmGoal goal, bool emptiesActivePlan)
    {
        int marks=goal.Marks.Length;
        return new("刷本计划", $"移除「{goal.Name}」？",
            marks==0 ? "仅从计划中移除此副本，自动结算记录会保留。" :
                $"同时删除此副本的 {marks} 条手动记录，自动结算记录会保留。",
            "移除副本", DialogTone.Destructive,
            emptiesActivePlan ? "这是计划中的最后一个副本，移除后将暂停自动战斗。" : null);
    }

    private void Options(object sender,RoutedEventArgs e)
    {
        var menu=Menu(sender);
        menu.Items.Add(Option("从材料估算添加缺少的副本",Model.CanImportFarm,Model.ImportFarm));
        menu.Items.Add(Option("重新计数",Model.CanAdjustFarm,()=>
        {
            int marks=Model.FarmLines.Sum(line=>line.Goal.Marks.Length);
            var message=(marks==0 ? "" : $"清空 {marks} 条手动记录，")+"从现在开始重新计算所有副本的进度。局数上限和资源记录会保留。";
            if(new ActionDialog("刷本计划", "所有副本从头计数？", message, "重新计数", DialogTone.Destructive,
                "已达标的副本可以再次运行。").Ask(this))
                Model.RestartFarm();
        }));
        menu.IsOpen=true;
    }

    private void Mark(object sender,RoutedEventArgs e)
    {
        if(sender is Button {DataContext:FarmLine row}) Model.ChangeFarm(row.Goal,"mark");
    }

    private void RowOptions(object sender,RoutedEventArgs e)
    {
        if(sender is not Button {DataContext:FarmLine row}) return;
        RowMenu((Button)sender,row).IsOpen=true;
    }

    private ContextMenu RowMenu(Button sender,FarmLine row)
    {
        var menu=Menu(sender);
        void Change(string action) => Model.ChangeFarm(row.Goal,action);
        var goal=row.Goal;
        void Choice(MenuItem parent,string name,bool selected,Action apply)
        {
            var item=Option(name,true,apply);
            item.FontFamily=menu.FontFamily;
            item.FontWeight=FontWeights.Normal;
            item.IsCheckable=true;
            item.IsChecked=selected;
            parent.Items.Add(item);
        }
        var tiers=new MenuItem {Header="副本难度",FontFamily=menu.FontFamily};
        Choice(tiers,"跟随战斗设置",goal.Tier==null,()=>Model.ConfigureFarm(goal,null,goal.Mode));
        foreach(var (name,tier) in PracticeSettings.Tiers.Select((name,i)=>(name,i)))
            Choice(tiers,name,goal.Tier==tier,()=>Model.ConfigureFarm(goal,tier,goal.Mode));
        var modes=new MenuItem {Header="战斗策略",FontFamily=menu.FontFamily};
        Choice(modes,"跟随战斗设置",goal.Mode==null,()=>Model.ConfigureFarm(goal,goal.Tier,null));
        foreach(var mode in PracticeSettings.Modes)
            Choice(modes,mode.Label,goal.Mode==mode.Id,()=>Model.ConfigureFarm(goal,goal.Tier,mode.Id));
        menu.Items.Add(tiers);
        menu.Items.Add(modes);
        menu.Items.Add(new Separator());
        menu.Items.Add(Option("上移",row.CanUp,()=>Change("up")));
        menu.Items.Add(Option("下移",row.CanDown,()=>Change("down")));
        menu.Items.Add(Option("撤销手动记录的一局",row.CanUndo,()=>Change("undo")));
        menu.Items.Add(new Separator());
        menu.Items.Add(Option("移除副本",true,()=>
        {
            if(RemoveDialog(goal, Model.FarmEnabled && Model.FarmLines.Length==1).Ask(this)) Change("remove");
        }));
        return menu;
    }
}
