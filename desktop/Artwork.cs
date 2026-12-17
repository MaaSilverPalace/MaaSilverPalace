using System.Windows;
using System.Windows.Media;

namespace MSA;

public sealed class Compass : FrameworkElement
{
    private static readonly Geometry Needle = Geometry.Parse(
        "M 24,0 L 28,18 40,8 30,20 48,24 30,28 40,40 28,30 24,48 20,30 8,40 18,28 0,24 18,20 8,8 20,18 Z " +
        "M 24,16 20,24 24,32 28,24 Z");
    protected override void OnRender(DrawingContext dc)
    {
        dc.PushTransform(new ScaleTransform(ActualWidth / 48, ActualHeight / 48));
        var gold = new SolidColorBrush(Color.FromRgb(241, 206, 147));
        dc.DrawEllipse(null, new Pen(gold, 1.15), new(24,24), 17.6, 17.6);
        dc.DrawGeometry(gold, null, Needle);
        dc.Pop();
    }
}
