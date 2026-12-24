param([switch]$SkipEngine, [switch]$IncludeLocalData, [switch]$Fast = $true)
$ErrorActionPreference = 'Stop'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:DOTNET_NOLOGO = '1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
Push-Location $PSScriptRoot
try {
    $dotnet = 'dotnet'
    if (Test-Path -LiteralPath '.local\dotnet\dotnet.exe') {
        $dotnet = "$PSScriptRoot\.local\dotnet\dotnet.exe"
        $env:DOTNET_ROOT = "$PSScriptRoot\.local\dotnet"
        $env:DOTNET_CLI_HOME = "$PSScriptRoot\.local\cli"
    }
    $target = "$PSScriptRoot\out\MaaSilverPalace"
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    # Keep native libraries beside the executable so startup works without write access to %TEMP%\.net.
    & $dotnet publish desktop\MaaSilverPalace.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=false -p:DebugType=None -o $target
    if ($LASTEXITCODE -ne 0) {throw 'Desktop build failed.'}

    if (!$SkipEngine) {
        if (!(Test-Path '.venv\Scripts\pyinstaller.exe')) {
            uv venv --allow-existing --python 3.12
            uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
            if ($LASTEXITCODE -ne 0) { throw 'Dependency setup failed.' }
        }
        # An explicit -Fast:$false omits DirectML even if installed in the venv.
        $visionArgs = @('--exclude-module', 'msa.batch_ocr')
        $work = "$PSScriptRoot\.local\pack"
        if ($Fast) {
            uv pip install --python .venv\Scripts\python.exe -r requirements-fast.txt
            if ($LASTEXITCODE -ne 0) { throw 'Fast OCR dependency setup failed.' }
            $visionArgs = @('--runtime-hook', "$PSScriptRoot\tools\fast_vision_hook.py")
            $work = "$PSScriptRoot\.local\pack-fast"
        }
        New-Item -ItemType Directory -Force -Path $work | Out-Null
        & .venv\Scripts\pyinstaller.exe --clean --noconfirm --noupx --console --onedir --name MaaSilverPalace.Engine --icon "$PSScriptRoot\desktop\App.ico" --log-level WARN --workpath "$work\work" --distpath "$work\dist" --specpath $work --paths $PSScriptRoot --add-data "$PSScriptRoot\assets;assets" --add-data "$PSScriptRoot\.venv\Lib\site-packages\maa\bin;maa\bin" --copy-metadata MaaFw --copy-metadata pillow --copy-metadata numpy --copy-metadata strenum @visionArgs "$PSScriptRoot\msa\__main__.py"
        if ($LASTEXITCODE -ne 0) { throw 'Worker build failed.' }
        New-Item -ItemType Directory -Force -Path "$target\engine" | Out-Null
        Copy-Item -Path "$work\dist\MaaSilverPalace.Engine\*" -Destination "$target\engine" -Recurse -Force
    }

    New-Item -ItemType Directory -Force -Path "$target\docs\preview" | Out-Null
    Copy-Item -LiteralPath 'desktop\Art\AshleyTransparent.png' -Destination "$target\docs\preview"
    $intro = [IO.File]::ReadAllText("$PSScriptRoot\README.md").Replace('desktop/Art/AshleyTransparent.png', 'docs/preview/AshleyTransparent.png')
    $intro = $intro -replace '\[([^\]]+)\]\((?:desktop|msa)/[^)]+\)', '$1'
    [IO.File]::WriteAllText("$target\README.md", $intro, [Text.UTF8Encoding]::new($false))
    Copy-Item -LiteralPath 'docs\usage.md','docs\dungeon-routes.md','docs\combat-roles.md','docs\reference.md' -Destination "$target\docs"
    New-Item -ItemType Directory -Force -Path "$target\docs\dev" | Out-Null
    Copy-Item -LiteralPath 'docs\dev\pc-adaptation-audit.md','docs\dev\capability-audit.md' -Destination "$target\docs\dev"
    # The portable distribution includes the compiled engine, not a source tree.
    foreach ($guideName in 'reference.md') {
        $guidePath = Join-Path "$target\docs" $guideName
        $guide = [IO.File]::ReadAllText($guidePath)
        $guide = $guide -replace '\[([^\]]+)\]\(\.\./(?:desktop|msa|tests|assets)/[^)]+\)', '$1'
        [IO.File]::WriteAllText($guidePath, $guide, [Text.UTF8Encoding]::new($false))
    }
    if (Test-Path -LiteralPath 'docs\preview') {
        Get-ChildItem -LiteralPath 'docs\preview' -Filter '*.png' -File | Copy-Item -Destination "$target\docs\preview" -Force
        if (Test-Path -LiteralPath 'docs\preview\motion.mp4') {
            Copy-Item -LiteralPath 'docs\preview\motion.mp4' -Destination "$target\docs\preview" -Force
        }
    }
    if ($IncludeLocalData -and (Test-Path -LiteralPath 'user')) {
        # Seed this computer's portable copy once. Never replace calibrated icons or history.
        $store = Join-Path $target 'user'
        New-Item -ItemType Directory -Force -Path "$store\templates" | Out-Null
        foreach ($file in Get-ChildItem -File -LiteralPath 'user') {
            if ($file.Name -notmatch '^(settings|history|dungeons)\.json$|^observations.*\.jsonl$') { continue }
            $destination = Join-Path $store $file.Name
            if (!(Test-Path -LiteralPath $destination)) { Copy-Item -LiteralPath $file.FullName -Destination $destination }
        }
        foreach ($folder in 'templates', 'templates-pc') {
            $sourceFolder = Join-Path 'user' $folder
            if (!(Test-Path -LiteralPath $sourceFolder)) { continue }
            $targetFolder = Join-Path $store $folder
            New-Item -ItemType Directory -Force -Path $targetFolder | Out-Null
            foreach ($icon in Get-ChildItem -LiteralPath $sourceFolder -File -Filter '*.png') {
                $meta = [IO.Path]::ChangeExtension($icon.FullName, '.json')
                $dest = Join-Path $targetFolder $icon.Name
                if (!(Test-Path -LiteralPath $meta) -or (Test-Path -LiteralPath $dest) -or (Test-Path -LiteralPath ([IO.Path]::ChangeExtension($dest,'.json')))) { continue }
                Copy-Item -LiteralPath $icon.FullName,$meta -Destination $targetFolder
            }
        }
    }
    Write-Output "Built $target\MaaSilverPalace.exe"
}
finally {
    Pop-Location
}
