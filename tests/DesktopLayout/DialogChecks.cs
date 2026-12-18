using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

internal static class DialogChecks
{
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
}
