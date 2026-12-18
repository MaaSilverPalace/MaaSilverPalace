using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace MSA;

public partial class MainWindow
{
    private TaskRow? draggedTask;
    private double pressY;
    private int dropIndex;

    private void FitTaskRows(object sender, SizeChangedEventArgs e) => FitTaskRows();

    private void FitTaskRows()
    {
        double remaining=QueueScroll.ActualHeight-1;
        if(vm.HasAvailableSingles) remaining-=26+30*vm.AvailableSingles.Length;
        double height=Math.Clamp(Math.Floor(remaining/vm.QueueRows.Length),26,48);
        TaskList.Tag=height;
        QueueScroll.Tag=height>=42 ? Visibility.Visible : Visibility.Collapsed;
    }

    private TaskRow? addingTask;
    private double singlePressY;

    private void StartSingleDrag(object sender,MouseButtonEventArgs e)
    {
        singlePressY=e.GetPosition(SingleList).Y;
    }

    private int InsertionIndex(Point position)
    {
        if(position.X<0 || position.X>TaskList.ActualWidth || position.Y<0 ||
           position.Y>TaskList.ActualHeight || TaskList.ActualHeight<=0) return -1;
        var height=TaskList.ActualHeight/vm.QueueRows.Length;
        return Math.Clamp((int)Math.Floor(position.Y/height+0.5)-1,0,vm.OrderedTasks.Length);
    }

    private void DragSingle(object sender,MouseEventArgs e)
    {
        if(!vm.Idle || e.LeftButton!=MouseButtonState.Pressed)
        {
            if(SingleList.IsMouseCaptured) SingleList.ReleaseMouseCapture();
            return;
        }
        if(addingTask==null)
        {
            if(Math.Abs(e.GetPosition(SingleList).Y-singlePressY)<SystemParameters.MinimumVerticalDragDistance ||
               Mouse.Captured is not Button { DataContext:TaskRow task } ||
               !vm.AvailableSingles.Contains(task) || !SingleList.CaptureMouse()) return;
            addingTask=task;
            SingleList.ForceCursor=true;
        }
        int target=InsertionIndex(e.GetPosition(TaskList));
        SingleList.Cursor=target<0 ? Cursors.No : Cursors.SizeNS;
        DropLine.Visibility=target<0 ? Visibility.Collapsed : Visibility.Visible;
        Canvas.SetTop(DropLine,(target+1)*TaskList.ActualHeight/vm.QueueRows.Length-1.5);
        e.Handled=true;
    }

    private void EndSingleDrag(object sender,MouseButtonEventArgs e)
    {
        if(addingTask is not {} task || !SingleList.IsMouseCaptured) return;
        int index=InsertionIndex(e.GetPosition(TaskList));
        SingleList.ReleaseMouseCapture();
        if(index>=0) AddToQueue(task,index);
        e.Handled=true;
    }

    private void ClearSingleDrag(object sender,MouseEventArgs e)
    {
        if(e.OriginalSource!=SingleList) return;
        addingTask=null;
        DropLine.Visibility=Visibility.Collapsed;
        SingleList.ClearValue(CursorProperty);
        SingleList.ClearValue(ForceCursorProperty);
    }

    private void SingleKey(object sender,KeyEventArgs e)
    {
        if(e.Key==Key.Escape && SingleList.IsMouseCaptured)
        {
            SingleList.ReleaseMouseCapture();
            e.Handled=true;
        }
        else if(e.Key==Key.Up && Keyboard.Modifiers==ModifierKeys.Control &&
                e.OriginalSource is Button {DataContext:TaskRow task})
        {
            AddToQueue(task,vm.OrderedTasks.Length);
            e.Handled=true;
        }
    }

    private void AddToQueue(TaskRow task,int index)
    {
        if(!vm.Idle) return;
        vm.AddSingle(task,index);
        FitTaskRows();
        if(vm.OrderedTasks.Contains(task)) OpenTaskSettings(task);
    }

    private void RemoveFromQueue(object sender,RoutedEventArgs e)
    {
        if(sender is not Button {DataContext:TaskRow task}) return;
        vm.RemoveSingle(task);
        FitTaskRows();
    }

    private void ResetQueueOrder(object sender,RoutedEventArgs e) => vm.RestoreTaskOrder();

    private void StartTaskDrag(object sender,MouseButtonEventArgs e)
    {
        // Let CheckBox handle a normal click. Take over capture only once the pointer moves.
        pressY=e.GetPosition(TaskList).Y;
    }

    private void DragTask(object sender,MouseEventArgs e)
    {
        if (!vm.Idle || e.LeftButton!=MouseButtonState.Pressed)
        {
            CancelTaskDrag();
            return;
        }
        double offset=e.GetPosition(TaskList).Y-pressY;
        if (draggedTask==null)
        {
            if (Math.Abs(offset)<SystemParameters.MinimumVerticalDragDistance ||
                Mouse.Captured is not CheckBox { DataContext:TaskRow { CanReorder:true } task } ||
                !TaskList.CaptureMouse()) return;
            draggedTask=task;
            TaskList.Cursor=Cursors.SizeNS;
            TaskList.ForceCursor=true;
        }
        PreviewTaskMove(draggedTask,offset);
        e.Handled=true;
    }

    // Only move the visuals during the gesture. Rebinding the list here would interrupt
    // mouse capture, write settings repeatedly and update the timer while still dragging.
    private void PreviewTaskMove(TaskRow task,double offset)
    {
        int from=Array.IndexOf(vm.OrderedTasks,task);
        if (from<0 || TaskList.ItemContainerGenerator.ContainerFromItem(task) is not ContentPresenter source ||
            source.ActualHeight<=0)
        {
            CancelTaskDrag();
            return;
        }
        double height=source.ActualHeight;
        offset=Math.Clamp(offset,-from*height,(vm.OrderedTasks.Length-1-from)*height);
        int target=from+(int)Math.Round(offset/height,MidpointRounding.AwayFromZero);
        if (source.RenderTransform is not TranslateTransform position)
        {
            Panel.SetZIndex(source,1);
            source.Tag="drag";
            source.RenderTransform=position=new TranslateTransform();
            dropIndex=from;
        }
        position.Y=offset;
        if (dropIndex==target) return;
        dropIndex=target;
        for (int i=0;i<vm.OrderedTasks.Length;i++)
        {
            if (i==from || TaskList.ItemContainerGenerator.ContainerFromItem(vm.OrderedTasks[i]) is not ContentPresenter item) continue;
            double dy=i>from && i<=target ? -height : i<from && i>=target ? height : 0;
            if (item.RenderTransform is not TranslateTransform shift)
            {
                if (dy==0) continue;
                item.RenderTransform=shift=new TranslateTransform();
            }
            if ((double)shift.GetAnimationBaseValue(TranslateTransform.YProperty)==dy) continue;
            double previous=shift.Y;
            shift.Y=dy;
            if (Motion.Allowed(item)) shift.BeginAnimation(TranslateTransform.YProperty,Motion.Ease(previous,dy,110));
        }
    }

    private void EndTaskDrag(object sender,MouseButtonEventArgs e)
    {
        if (draggedTask==null || !TaskList.IsMouseCaptured) return;
        var task=draggedTask;
        int target=dropIndex;
        CancelTaskDrag();
        vm.MoveTask(task,target);
        e.Handled=true;
    }

    private void CancelTaskDrag()
    {
        if (TaskList.IsMouseCaptured) TaskList.ReleaseMouseCapture();
        if (SingleList.IsMouseCaptured) SingleList.ReleaseMouseCapture();
    }

    private void ClearTaskDrag(object sender,MouseEventArgs e)
    {
        if (e.OriginalSource!=TaskList) return;
        ClearTaskPreview();
    }

    private void ClearTaskPreview()
    {
        draggedTask=null;
        TaskList.ClearValue(CursorProperty);
        TaskList.ClearValue(ForceCursorProperty);
        foreach (var task in vm.OrderedTasks)
        {
            if (TaskList.ItemContainerGenerator.ContainerFromItem(task) is not ContentPresenter item) continue;
            item.ClearValue(RenderTransformProperty);
            item.ClearValue(Panel.ZIndexProperty);
            item.ClearValue(TagProperty);
        }
    }

    private void MoveTaskByKey(object sender,KeyEventArgs e)
    {
        var key=e.Key==Key.System ? e.SystemKey : e.Key;
        if (!vm.Idle || draggedTask!=null || Keyboard.Modifiers!=ModifierKeys.Alt ||
            key is not (Key.Up or Key.Down) || e.OriginalSource is not CheckBox { DataContext:TaskRow { CanReorder:true } task }) return;
        e.Handled=true;
        vm.MoveTask(task,Array.IndexOf(vm.OrderedTasks,task)+(key==Key.Up ? -1 : 1));
        TaskList.UpdateLayout();
        if (TaskList.ItemContainerGenerator.ContainerFromItem(task) is ContentPresenter item &&
            TaskList.ItemTemplate.FindName("QueueCheck",item) is CheckBox check) check.Focus();
    }
}
