using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using Microsoft.Win32;
using Path = System.IO.Path;

namespace MSA;

public partial class MainWindow : Window
{
    private void ClearImage()
    {
        png = null;
        box = null;
        cropStart = null;
        PreviewImage.Source = null;
        Marks.Children.Clear();
        ImageHint.Visibility = Visibility.Visible;
        Selection.Visibility = Visibility.Collapsed;
        Scene.Text = "等待画面";
        ImageSize.Text = CropSize.Text = "";
        SaveCropButton.IsEnabled = false;
    }

    private void SetImage(JsonElement e)
    {
        ClearImage();
        png = e.Text("png");
        var frame = new BitmapImage();
        using var stream = new MemoryStream(Convert.FromBase64String(png));
        frame.BeginInit();
        frame.CacheOption = BitmapCacheOption.OnLoad;
        frame.StreamSource = stream;
        frame.EndInit();
        frame.Freeze();
        PreviewImage.Source = frame;
        ImageCanvas.Width = PreviewImage.Width = frame.PixelWidth;
        ImageCanvas.Height = PreviewImage.Height = frame.PixelHeight;
        ImageHint.Visibility = Visibility.Collapsed;
        ImageSize.Text = $"{frame.PixelWidth} × {frame.PixelHeight}";
        foreach (var hit in e.GetProperty("boxes").EnumerateArray())
        {
            var rect = new Rectangle
            {
                Width = hit[2].GetInt32(), Height = hit[3].GetInt32(), Stroke = Brushes.Aquamarine,
                StrokeThickness = Math.Max(2, frame.PixelWidth / 600.0)
            };
            Canvas.SetLeft(rect, hit[0].GetInt32());
            Canvas.SetTop(rect, hit[1].GetInt32());
            Marks.Children.Add(rect);
        }
        var icons = e.GetProperty("icons").GetArrayLength();
        vm.Phase = e.Text("message");
        Scene.Text = $"{vm.Phase}   ·   {Marks.Children.Count} 个识别框" + (icons > 0 ? $"   ·   {icons} 个模板命中" : "");
        vm.Log($"只读识别 · {ImageSize.Text} · {vm.Phase}");
    }

    private async void Capture(object sender, RoutedEventArgs e) => await Grab();
    private async Task Grab()
    {
        if (vm.Busy) return;
        ClearImage();
        if (device == null || !vm.MatchesDevice(device.Serial)) { Fail("未连接所选设备，可导入本地图片。"); return; }
        Scene.Text = "正在截取游戏画面并识别…";
        var serial = device.Serial;
        var status = await Perform(Scene.Text,
            ct => worker.Request(new { op = "preview", serial, pc=vm.IsPc, fastCapture=vm.FastCapture }, Handle, ct),
            foregroundGame: vm.IsPc);
        if (status == "stopped") Scene.Text = "已停止";
    }

    private async void ImportImage(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFileDialog { Filter = "游戏截图|*.png;*.jpg;*.jpeg;*.bmp" };
        if (dialog.ShowDialog(this) == true) await InspectFile(dialog.FileName);
    }
    private async Task InspectFile(string file)
    {
        ClearImage();
        Scene.Text = "正在识别本地图片…";
        await Perform(Scene.Text, async ct =>
        {
            if (new FileInfo(file).Length > 18 * 1024 * 1024) throw new IOException("图片超过 18 MB，请先缩小截图。");
            var data = Convert.ToBase64String(await File.ReadAllBytesAsync(file, ct));
            return await worker.Request(new { op = "inspect", pc=vm.IsPc, png = data }, Handle, ct);
        });
        if (png == null) Scene.Text = vm.Phase;
    }

    private void ToggleMarks(object sender, RoutedEventArgs e)
    {
        if (Marks != null) Marks.Visibility = ((CheckBox)sender).IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
    }

    private void StartCrop(object sender, MouseButtonEventArgs e)
    {
        if (vm.Busy || png == null) return;
        cropStart = e.GetPosition(ImageCanvas);
        ImageCanvas.CaptureMouse();
        Selection.Visibility = Visibility.Visible;
        UpdateCrop(cropStart.Value);
    }
    private void MoveCrop(object sender, MouseEventArgs e)
    {
        if (cropStart.HasValue) UpdateCrop(e.GetPosition(ImageCanvas));
    }
    private void EndCrop(object sender, MouseButtonEventArgs e)
    {
        if (!cropStart.HasValue) return;
        UpdateCrop(e.GetPosition(ImageCanvas));
        cropStart = null;
        ImageCanvas.ReleaseMouseCapture();
    }
    private void UpdateCrop(Point p)
    {
        if (cropStart is not Point origin) return;
        var area = Rect.Intersect(new Rect(origin, p), new Rect(0, 0, ImageCanvas.Width, ImageCanvas.Height));
        if (area.IsEmpty) return;
        Canvas.SetLeft(Selection, area.X); Canvas.SetTop(Selection, area.Y);
        Selection.Width = area.Width; Selection.Height = area.Height;
        box = [(int)area.X, (int)area.Y, (int)area.Width, (int)area.Height];
        CropSize.Text = $"{box[2]} × {box[3]}";
        SaveCropButton.IsEnabled = box[2] >= 12 && box[3] >= 12;
    }

    private async void SaveCrop(object sender, RoutedEventArgs e)
    {
        if (box == null || png == null || Role.SelectedItem is not ComboBoxItem role) return;
        var key = (string)role.Tag;
        var outcome = await Perform("正在验证模板…", ct =>
            worker.Request(new { op = "calibrate", pc=vm.IsPc, key, png, box }, Handle, ct));
        if (outcome == "done") Scene.Text = "模板已保存   ·   " + Scene.Text;
    }

    private void OpenTemplates(object sender, RoutedEventArgs e)
    {
        try
        {
            var folder = Directory.CreateDirectory(vm.TemplateDirectory);
            Process.Start(new ProcessStartInfo { FileName = folder.FullName, UseShellExecute = true });
        }
        catch (Exception ex) { Fail(ex.Message); }
    }
}
