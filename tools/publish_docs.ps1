param([Parameter(Mandatory)][string]$Target)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$Target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Target)
# This script also prunes stale preview media. Only operate inside the build tree.
if (!$Target.StartsWith("$root\out\", [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Publish documentation to a directory under out/.'
}

$guides = @(
    'README.md', 'docs/usage.md', 'docs/dungeon-routes.md', 'docs/combat-roles.md', 'docs/cinderella-detective.md',
    'docs/reference.md', 'docs/architecture.md', 'docs/auto-mas.md',
    'docs/dev/pc-adaptation-audit.md', 'docs/dev/capability-audit.md'
)
$preview = Join-Path $Target 'docs\preview'
New-Item -ItemType Directory -Force -Path $preview | Out-Null
$media = @{}
foreach ($path in $guides) {
    $text = [IO.File]::ReadAllText((Join-Path $root $path))
    $text = $text.Replace('desktop/Art/AshleyTransparent.png', 'docs/preview/AshleyTransparent.png')
    # Keep the labels of source links: the portable build has no source tree.
    $text = $text -replace '\[([^\]]+)\]\((?:\.\./)*(?:desktop|msa|assets|tests|tools|integrations)/[^)]+\)', '$1'
    $dest = Join-Path $Target $path
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null
    [IO.File]::WriteAllText($dest, $text, [Text.UTF8Encoding]::new($false))

    # README, docs/ and docs/dev/ use different relative paths to the same flat directory.
    $pattern = '(?:\]\(|(?:src|href)=["''])(?:docs/|\.\./|\./)?preview/([^/\\:"''?#)]+\.(?:png|mp4))(?=["'')?#])'
    foreach ($match in [regex]::Matches($text, $pattern, 'IgnoreCase')) {
        $name = $match.Groups[1].Value
        $media[$name] = Join-Path $root "docs\preview\$name"
    }
}
if ($media.ContainsKey('AshleyTransparent.png')) {
    $media['AshleyTransparent.png'] = Join-Path $root 'desktop\Art\AshleyTransparent.png'
}
foreach ($source in $media.Values) {
    Copy-Item -LiteralPath $source -Destination $preview -Force
}
Get-ChildItem -LiteralPath $preview -File | Where-Object {
    $_.Extension -in '.png', '.mp4' -and !$media.ContainsKey($_.Name)
} | Remove-Item
