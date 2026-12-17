using System.Windows;
using System.Windows.Input;

namespace MSA;

public partial class App : Application
{
    private void DragDialog(object sender, MouseButtonEventArgs e)
    {
        if(e.LeftButton==MouseButtonState.Pressed) Window.GetWindow((DependencyObject)sender)?.DragMove();
    }

    private void DismissDialog(object sender, RoutedEventArgs e) => Window.GetWindow((DependencyObject)sender)?.Close();
}
