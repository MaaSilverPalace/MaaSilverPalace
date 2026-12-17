using System.IO;
using System.Windows;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using MSA;

internal static class DialogChecks
{
    // Exercise WPF's modal loop on a blank owner without connecting to a player.
    public static void CheckModal()
    {
        var owner=new Window {Width=800,Height=600,Opacity=0,ShowInTaskbar=false,ShowActivated=false};
        owner.Show();
        foreach(var operation in new[] {"Escape","Enter","Close","Cancel","Accept","Info"})
        {
            var dialog=operation=="Info" ? new ActionDialog("本次收支","设备不符","切换设备后再试。") :
                FarmPlanner.RemoveDialog(new FarmGoal("重案回顾","凶手的执意",3,[]),true);
            dialog.Opacity=0;
            var timeout=new DispatcherTimer {Interval=TimeSpan.FromSeconds(2)};
            Exception? failure=null;
            timeout.Tick+=(_,_)=>{ failure=new TimeoutException(operation); dialog.Close(); };
            dialog.ContentRendered+=(_,_) =>
            {
                try
                {
                    var initial=(Button)dialog.FindName(operation=="Info" ? "Accept" : "Cancel");
                    if(dialog.Owner!=owner || dialog.ActualHeight<200 || !initial.IsKeyboardFocused)
                        throw new InvalidOperationException($"Modal {operation} height {dialog.ActualHeight}, focus {Keyboard.FocusedElement}");
                    if(operation is "Escape" or "Enter")
                        AccessKeyManager.ProcessKey(PresentationSource.FromVisual(dialog),operation=="Escape" ? "\x1b" : "\r",false);
                    else
                    {
                        var button=operation=="Close" ? (Button)dialog.Template.FindName("CloseDialog",dialog) :
                            (Button)dialog.FindName(operation=="Info" ? "Accept" : operation);
                        var peer=new ButtonAutomationPeer(button);
                        ((IInvokeProvider)peer.GetPattern(PatternInterface.Invoke)!).Invoke();
                    }
                }
                catch(Exception ex) { failure=ex; dialog.Close(); }
            };
            timeout.Start();
            bool result=dialog.Ask(owner);
            timeout.Stop();
            if(failure!=null) throw failure;
            if(result!=(operation is "Accept" or "Info")) throw new InvalidOperationException("Unexpected choice for "+operation);
            Console.WriteLine($"Modal {operation} returned {result}.");
        }
        owner.Close();
    }

    public static void Save(Window dialog,string output,string name,double scale=1)
    {
        dialog.ApplyTemplate();
        var root=(FrameworkElement)dialog.Template.FindName("DialogFrame",dialog);
        dialog.Dispatcher.Invoke(()=>{},DispatcherPriority.ApplicationIdle);
        root.Measure(new Size(dialog.Width,double.PositiveInfinity));
        root.Arrange(new Rect(0,0,dialog.Width,root.DesiredSize.Height));
        root.UpdateLayout();
        if(dialog.IsLoaded || root.ActualHeight<120 || root.ActualWidth<390 ||
           dialog.Template.FindName("CloseDialog",dialog) is not Button {IsTabStop:false})
            throw new InvalidOperationException($"Unexpected dialog frame for {name} ({root.ActualWidth}x{root.ActualHeight}, loaded={dialog.IsLoaded})");
        var bitmap=new RenderTargetBitmap((int)Math.Ceiling(dialog.Width*scale),
            (int)Math.Ceiling(root.DesiredSize.Height*scale),96*scale,96*scale,PixelFormats.Pbgra32);
        bitmap.Render(root);
        var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var file=File.Create(Path.Combine(output,name+".png"));
        encoder.Save(file);
    }

    public static void Run(Workspace vm,string output)
    {
        var goal=new FarmGoal("重案回顾","凶手的执意",3,[]);
        var empty=FarmPlanner.RemoveDialog(goal,false);
        var marked=FarmPlanner.RemoveDialog(goal with {Marks=[DateTime.Today.AddDays(-1),DateTime.Now]},true);
        var battle=ActionDialog.Battle(vm,vm.EffectiveBattle(vm.NextBattle)!);
        var timer=ActionDialog.Timer(vm);
        var daily=ActionDialog.Timer(new Workspace {TimerDaily=true});
        var info=new ActionDialog("本次收支","当前设备与记录不符","请先切换到这条记录对应的设备。");
        var many=new ActionDialog("自动战斗","开始本次运行？",string.Join("\n",Enumerable.Repeat(vm.NextBattle.Confirmation,10)),
            "开始运行",DialogTone.Run);
        foreach(var (dialog,name) in new[] { (empty,"remove-stage"),(marked,"remove-last"),(battle,"confirm-battle"),
            (timer,"confirm-timer"),(daily,"confirm-daily-timer"),(info,"device-info"),(many,"long-confirmation") })
        {
            Save(dialog,output,name);
            var cancel=(Button)dialog.FindName("Cancel");
            var accept=(Button)dialog.FindName("Accept");
            var initial=dialog==info ? accept : cancel;
            var text=((TextBlock)dialog.FindName("Message")).Text;
            var scroll=(ScrollViewer)dialog.FindName("Details");
            if(!initial.IsCancel || !initial.IsDefault || FocusManager.GetFocusedElement(dialog)!=initial ||
               (cancel.Visibility==Visibility.Collapsed)!=(dialog==info) || (accept.IsDefault && dialog!=info) ||
               (dialog==many && scroll.ScrollableHeight<=0) || (scroll.ScrollableHeight>0)!=scroll.IsTabStop ||
               accept.ActualHeight<32 ||
               (dialog==daily && ((TextBlock)dialog.FindName("Limit")).Text!="每次最多 30 精力") ||
               (dialog==battle && (!text.Contains("4 局以内") || !text.Contains("不会消耗晶体"))) ||
               (dialog==empty && text.Contains("手动记录")) ||
               (dialog==marked && (!text.Contains("2 条手动记录") || !text.Contains("自动结算记录会保留") ||
                   !((TextBlock)dialog.FindName("Note")).Text.Contains("暂停自动战斗"))))
                throw new InvalidOperationException("Unexpected confirmation state for "+name);
            if(dialog==marked) Save(dialog,output,"remove-last-large",1.5);
            dialog.Close();
        }
    }
}
