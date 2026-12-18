using System.Windows;
using System.Windows.Media;

namespace MSA;

public sealed class Compass : FrameworkElement
{
    private static readonly Geometry Needle = Geometry.Parse(
        "M 24,1 L 28,18 40,8 30,20 47,24 30,28 40,40 28,30 24,47 20,30 8,40 18,28 1,24 18,20 8,8 20,18 Z " +
        "M 24,17 20.5,24 24,31 27.5,24 Z");

    protected override void OnRender(DrawingContext dc)
    {
        dc.PushTransform(new ScaleTransform(ActualWidth / 48, ActualHeight / 48));
        var ring = new SolidColorBrush(Color.FromArgb(145, 242, 206, 142));
        var gold = new LinearGradientBrush(
            Color.FromRgb(252, 228, 178),
            Color.FromRgb(229, 187, 114),
            new Point(0, 0), new Point(1, 1));
        dc.DrawEllipse(null, new Pen(ring, 1.35), new(24, 24), 18.2, 18.2);
        dc.DrawGeometry(gold, null, Needle);
        dc.DrawEllipse(new SolidColorBrush(Color.FromRgb(255, 244, 218)), null, new(24, 24), 2.1, 2.1);
        dc.Pop();
    }
}
