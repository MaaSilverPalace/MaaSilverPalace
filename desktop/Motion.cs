using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;

namespace MSA;

// Transitions only affect presentation. No timers, delayed actions or layout changes.
public static class Motion
{
    internal static bool Allowed(FrameworkElement element) => element.IsVisible &&
        SystemParameters.ClientAreaAnimation && Window.GetWindow(element)?.WindowState != WindowState.Minimized &&
        (Window.GetWindow(element) ?? PresentationSource.FromVisual(element)?.RootVisual as FrameworkElement)
            is { DataContext: Workspace { Animations: true } };

    internal static DoubleAnimation Ease(double from, double to, int ms) => new(from, to,
        TimeSpan.FromMilliseconds(ms))
    {
        EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
        FillBehavior = FillBehavior.Stop
    };

    public static readonly DependencyProperty RevealProperty = DependencyProperty.RegisterAttached(
        "Reveal", typeof(bool), typeof(Motion), new PropertyMetadata(false, (d, e) =>
        {
            var view = (FrameworkElement)d;
            if ((bool)e.NewValue) view.IsVisibleChanged += OnVisible;
            else view.IsVisibleChanged -= OnVisible;
        }));
    public static bool GetReveal(DependencyObject d) => (bool)d.GetValue(RevealProperty);
    public static void SetReveal(DependencyObject d, bool value) => d.SetValue(RevealProperty, value);

    private static void OnVisible(object sender, DependencyPropertyChangedEventArgs e)
    {
        if (sender is not FrameworkElement view) return;
        if (!(bool)e.NewValue)
        {
            // A tab may be hidden and shown again before its previous fade ends.
            if (view.RenderTransform is TranslateTransform translate)
            {
                translate.BeginAnimation(TranslateTransform.YProperty, null);
                view.BeginAnimation(UIElement.OpacityProperty, null);
            }
            return;
        }
        if (!Allowed(view)) return;
        // Switching pages also makes the selected tab visible. Fade and
        // translate that subtree only once, but still animate later tab clicks.
        for (var parent = VisualTreeHelper.GetParent(view); parent is Visual; parent = VisualTreeHelper.GetParent(parent))
            if (parent is FrameworkElement { RenderTransform: TranslateTransform { HasAnimatedProperties:true } } && GetReveal(parent))
                return;
        Enter(view, 7, 190);
    }

    internal static void Enter(FrameworkElement view, double offset, int ms)
    {
        var translate = new TranslateTransform();
        view.RenderTransform = translate;
        var slide = Ease(offset, 0, ms);
        slide.Completed += (_, _) => translate.BeginAnimation(TranslateTransform.YProperty, null);
        translate.BeginAnimation(TranslateTransform.YProperty, slide);
        view.BeginAnimation(UIElement.OpacityProperty, Ease(.46, 1, ms - 40));
    }

    public static readonly DependencyProperty CaptionProperty = DependencyProperty.RegisterAttached(
        "Caption", typeof(string), typeof(Motion), new PropertyMetadata("", (d, e) =>
        {
            var label = (TextBlock)d;
            label.Text = (string?)e.NewValue ?? "";
            if (Allowed(label)) Enter(label, 4, 155);
        }));
    public static string GetCaption(DependencyObject d) => (string)d.GetValue(CaptionProperty);
    public static void SetCaption(DependencyObject d, string value) => d.SetValue(CaptionProperty, value);

    public static readonly DependencyProperty PercentProperty = DependencyProperty.RegisterAttached(
        "Percent", typeof(double), typeof(Motion), new PropertyMetadata(0d, (d,e) =>
        {
            var meter = (ProgressBar)d;
            var fill = meter.Template?.FindName("PART_Indicator", meter) as Decorator;
            var scale = fill?.RenderTransform as ScaleTransform;
            double start = meter.Value * (scale?.ScaleX ?? 1);
            double end = Math.Clamp((double)e.NewValue, 0, 100);
            // Let ProgressBar lay out its real width once. Only the rendered
            // fill interpolates, including when a newer reading interrupts it.
            meter.Value = end;
            if (fill == null || end == 0 || start == end || !Allowed(meter))
            {
                scale?.BeginAnimation(ScaleTransform.ScaleXProperty, null);
                return;
            }
            if (scale == null) fill.RenderTransform = scale = new ScaleTransform();
            scale.BeginAnimation(ScaleTransform.ScaleXProperty, Ease(start / end, 1, 230));
        }));
    public static double GetPercent(DependencyObject d) => (double)d.GetValue(PercentProperty);
    public static void SetPercent(DependencyObject d, double value) => d.SetValue(PercentProperty, value);

    public static void Connect(FrameworkElement window)
    {
        var previous = new Dictionary<string, RadioButton>();
        window.AddHandler(ToggleButton.CheckedEvent, new RoutedEventHandler(OnChecked), true);
        window.AddHandler(ToggleButton.UncheckedEvent, new RoutedEventHandler(OnChecked), true);
        window.AddHandler(UIElement.PreviewMouseLeftButtonDownEvent, new MouseButtonEventHandler(OnPress), true);
        void OnChecked(object sender, RoutedEventArgs e)
        {
            if (e.OriginalSource is CheckBox toggle && Allowed(toggle) &&
                toggle.Template?.FindName("Dot", toggle) is FrameworkElement dot)
            {
                // The template already positions the thumb at its final edge.
                Slide(dot, toggle.IsChecked == true ? -20 : 20, false);
            }
            if (e.OriginalSource is not RadioButton radio || string.IsNullOrEmpty(radio.GroupName)) return;
            if (radio.IsChecked != true) { previous[radio.GroupName] = radio; return; }
            if (!Allowed(radio) || !previous.TryGetValue(radio.GroupName, out var old) ||
                !old.IsVisible || old == radio) return;
            bool rail = radio.GroupName == "Pages";
            var part = rail ? "Bar" : "Accent";
            if (old.Template?.FindName(part, old) is not FrameworkElement from ||
                radio.Template?.FindName(part, radio) is not FrameworkElement to) return;
            Point delta = from.TranslatePoint(new Point(from.ActualWidth / 2, 0), to);
            Slide(to, rail ? delta.Y : delta.X - to.ActualWidth / 2, rail);
        }
    }

    private static void Slide(FrameworkElement part, double distance, bool vertical)
    {
        var move = new TranslateTransform();
        part.RenderTransform = move;
        move.BeginAnimation(vertical ? TranslateTransform.YProperty : TranslateTransform.XProperty,
            Ease(distance, 0, vertical ? 205 : 165));
    }

    private static void OnPress(object sender, MouseButtonEventArgs e)
    {
        for (DependencyObject? p = e.OriginalSource as Visual; p is Visual; p = VisualTreeHelper.GetParent(p))
        {
            if (p is not Button button) continue;
            if (!button.IsEnabled || !Allowed(button) || button.ActualWidth > 230 ||
                button.RenderTransform is not MatrixTransform and not ScaleTransform) return;
            double ratio = button.ActualWidth < 50 ? .91 : .975;
            var scale = new ScaleTransform();
            button.RenderTransformOrigin = new(.5, .5);
            button.RenderTransform = scale;
            scale.BeginAnimation(ScaleTransform.ScaleXProperty, Ease(ratio, 1, 175));
            scale.BeginAnimation(ScaleTransform.ScaleYProperty, Ease(ratio, 1, 175));
            return;
        }
    }

    public static void Lift(object sender, MouseEventArgs e)
    {
        var tile = (Button)sender;
        if (!Allowed(tile)) { tile.ClearValue(UIElement.RenderTransformProperty); return; }
        var move = tile.RenderTransform as TranslateTransform ?? new TranslateTransform();
        tile.RenderTransform = move;
        var start = move.Y;
        double end = tile.IsMouseOver ? -2 : 0;
        move.Y = end;
        move.BeginAnimation(TranslateTransform.YProperty, Ease(start, end, 145));
    }
}
