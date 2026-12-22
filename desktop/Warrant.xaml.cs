using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Warrant : UserControl
{
    public Warrant() => InitializeComponent();
    public event Action? ClaimRequested;
    private void SelectAllChronicles(object sender,RoutedEventArgs e)
    {
        if(DataContext is not Workspace {Idle:true} vm) return;
        foreach(var choice in vm.WarrantChoices) choice.Selected=true;
        vm.ClaimWarrant=true;
    }
    private void Claim(object sender,RoutedEventArgs e) => ClaimRequested?.Invoke();
}
