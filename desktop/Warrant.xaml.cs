using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Warrant : UserControl
{
    public Warrant() => InitializeComponent();
    public event Action? ClaimRequested;
    private void Claim(object sender,RoutedEventArgs e) => ClaimRequested?.Invoke();
}
