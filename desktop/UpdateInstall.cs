using System.ComponentModel;
using System.IO;
using System.Net.Http;

namespace MSA;

public sealed partial class UpdateChecker
{
    private CancellationTokenSource? installing;
    private string installStatus = "";
    public bool IsInstalling => installing != null;

    private UpdateRelease? SelectedPackage => HasPackage && cache.Tag != null
        ? new(cache.Tag, cache.Source ?? "", PackageName: cache.PackageName, PackageBytes: cache.PackageBytes,
              PackageSha256: cache.PackageSha256, UpdateType: cache.UpdateType ?? "")
        : null;
    public bool CanInstall => SelectedPackage is { } release && UpdateDownload.Supports(release);
    public bool CanActOnRelease => IsInstalling ? !installing!.IsCancellationRequested : CanCheck && CanVerify;
    public string ReleaseAction => IsInstalling
        ? installing!.IsCancellationRequested ? "取消中…" : "取消更新"
        : CanInstall ? "立即更新" : "查看发布页";
    public string ReleaseHint => IsInstalling ? "取消下载和安装，继续使用当前版本"
        : CanInstall ? "下载并校验官方完整包，退出助手后在原目录安装并重启，保留本地数据"
        : "缺少可验证的正式版完整包，请在发布页查看详情";

    public void CancelInstall()
    {
        if (installing == null) return;
        installing.Cancel();
        Changed();
    }

    // Only the explicit button reaches here. Never authorize installation from
    // a cached release or a conditional 304 response alone.
    public async Task<bool> InstallAsync(
        Func<UpdateRelease, IProgress<string>, CancellationToken, Task> prepare, HttpClient? client = null)
    {
        if (IsInstalling || !CanActOnRelease || !CanInstall || SelectedPackage is not { } selected)
            return false;

        using var cancel = new CancellationTokenSource();
        installing = cancel;
        installStatus = "正在核对 GitHub 正式版…";
        verifiedSha256 = null;
        helperMessage = null;
        helperTone = "muted";
        Changed();
        try
        {
            var outcome = await GitHubUpdateSource.Instance.FetchAsync(new(Current), client, cancel.Token);
            cancel.Token.ThrowIfCancellationRequested();
            if (outcome.Release is not { } current)
                throw new InvalidDataException(outcome.Error ?? "未确认官方发布信息，请重新检查更新。");
            if (!UpdateDownload.Supports(current) || selected.Tag != current.Tag ||
                selected.PackageBytes != current.PackageBytes || selected.PackageSha256 != current.PackageSha256)
                throw new InvalidDataException("正式版或校验信息已变化，请重新检查更新。");

            var progress = new Progress<string>(message =>
            {
                if (installing != cancel || cancel.IsCancellationRequested) return;
                installStatus = message;
                Changed(nameof(Status));
            });
            await prepare(current, progress, cancel.Token);
            return true;
        }
        catch (OperationCanceledException)
        {
            SetHelper(cancel.IsCancellationRequested ? "已取消更新，继续使用当前版本。" : "下载超时，请稍后重试。");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException
                                   or HttpRequestException or InvalidOperationException or Win32Exception
                                   or NotSupportedException or ArgumentException)
        {
            var reason = ex switch
            {
                UnauthorizedAccessException => "安装目录不可写，请将助手移至可写目录。",
                HttpRequestException => "无法下载官方更新包，请检查网络后重试。",
                _ => ex.Message
            };
            SetHelper("更新未完成 · " + reason, "error");
        }
        finally
        {
            installing = null;
            Changed();
        }
        return false;
    }
}
