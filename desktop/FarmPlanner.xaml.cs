using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;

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
                string label=exists ? "已添加" : stage.Category=="重案回顾" ? "60 精力 · 周本" : "30 精力";
                var item=Option($"{stage.Name}    ·    {label}",!exists,()=>Model.AddFarm(stage));
                item.ToolTip=stage.Material;
                group.Items.Add(item);
            }
            menu.Items.Add(group);
        }
        menu.IsOpen=true;
    }

    private void Options(object sender,RoutedEventArgs e)
    {
        var menu=Menu(sender);
        menu.Items.Add(Option("从材料估算添加缺少的副本",Model.CanImportFarm,Model.ImportFarm));
        menu.Items.Add(Option("重新计数", Model.CanAdjustFarm, Model.RestartFarm));
        menu.IsOpen=true;
    }

    private void Mark(object sender,RoutedEventArgs e)
    {
        if(sender is Button {DataContext:FarmLine row}) Model.ChangeFarm(row.Goal,"mark");
    }

    private void LimitInput(object sender,TextCompositionEventArgs e) =>
        e.Handled=e.Text.Any(c=>c is <'0' or >'9');

    private void LimitPaste(object sender,DataObjectPastingEventArgs e)
    {
        if(!e.DataObject.GetDataPresent(DataFormats.UnicodeText) ||
           e.DataObject.GetData(DataFormats.UnicodeText) is not string raw ||
           raw.Trim() is not {Length:>0} text || text.Any(c=>c is <'0' or >'9'))
            e.CancelCommand();
    }

    private void LimitFocus(object sender,KeyboardFocusChangedEventArgs e)
    {
        if(sender is TextBox box) box.SelectAll();
    }

    private void LimitKey(object sender,KeyEventArgs e)
    {
        if(sender is not TextBox {DataContext:FarmLine row} box) return;
        switch(e.Key)
        {
            case Key.Space:
                e.Handled=true;
                break;
            case Key.Enter:
                CommitLimit(box,row);
                Keyboard.ClearFocus();
                e.Handled=true;
                break;
            case Key.Escape:
                box.Text=row.Limit.ToString();
                box.SelectAll();
                e.Handled=true;
                break;
            case Key.Up or Key.Down:
                int current=int.TryParse(box.Text.Trim(),out int n) ? n : row.Limit;
                box.Text=Math.Clamp(current+(e.Key==Key.Up ? 1 : -1),1,99).ToString();
                box.SelectAll();
                e.Handled=true;
                break;
        }
    }

    private void LimitCommit(object sender,RoutedEventArgs e)
    {
        if(sender is TextBox {DataContext:FarmLine row} box) CommitLimit(box,row);
    }

    private static void CommitLimit(TextBox box,FarmLine row)
    {
        int limit=int.TryParse(box.Text.Trim(),out int value) ? Math.Clamp(value,1,99) : row.Limit;
        if(limit!=row.Limit) row.Limit=limit;
        else box.Text=row.Limit.ToString();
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
        if(goal.Mode==PracticeSettings.LegacyBasic.Id)
            modes.Items.Add(new MenuItem { Header=PracticeSettings.LegacyBasic.Label,
                IsChecked=true, IsEnabled=false, FontFamily=menu.FontFamily });
        foreach(var mode in PracticeSettings.Modes)
            Choice(modes,mode.Label,goal.Mode==mode.Id,()=>Model.ConfigureFarm(goal,goal.Tier,mode.Id));
        menu.Items.Add(tiers);
        menu.Items.Add(modes);
        menu.Items.Add(new Separator());
        menu.Items.Add(Option("上移",row.CanUp,()=>Change("up")));
        menu.Items.Add(Option("下移",row.CanDown,()=>Change("down")));
        menu.Items.Add(Option("撤销手动记录的一局",row.CanUndo,()=>Change("undo")));
        menu.Items.Add(new Separator());
        menu.Items.Add(Option("移除副本", true, () => Change("remove")));
        return menu;
    }
}
