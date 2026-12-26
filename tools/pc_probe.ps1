# Run from the checkout containing this script, using its own or the main worktree's venv.
#   .\tools\pc_probe.ps1 status
#   .\tools\pc_probe.ps1 -Admin peak --points 500
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function ConvertTo-ProbeArgument([string]$value) {
    # Start-Process joins ArgumentList with spaces. Escape for the Windows argv parser.
    '"' + ($value -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

Push-Location -LiteralPath $root
try {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python -PathType Leaf) -and (Get-Command git.exe -ErrorAction SilentlyContinue)) {
        $common = git.exe rev-parse --path-format=absolute --git-common-dir
        if ($LASTEXITCODE -eq 0 -and $common) {
            $python = Join-Path (Split-Path -Parent $common) '.venv\Scripts\python.exe'
        }
    }
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
        $python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
    }

    $module = @('-B', '-X', 'utf8', '-u', '-m', 'tools.pc_probe')
    if ($args.Count -eq 0 -or $args[0] -ne '-Admin') {
        & $python @module @args
        exit $LASTEXITCODE
    }

    $forward = @($args | Select-Object -Skip 1)
    $arguments = $module + $forward
    $logOption = [array]::IndexOf($forward, '--log')
    if ($logOption -ge 0 -and $logOption + 1 -lt $forward.Count) {
        $log = $forward[$logOption + 1]
    }
    else {
        $folder = Join-Path $root '.local\pc-probe'
        [void](New-Item -ItemType Directory -Force -Path $folder)
        $log = Join-Path $folder ("{0:yyyyMMdd-HHmmss-fff}-{1}.log" -f (Get-Date), $PID)
        $arguments = $module + @('--log', $log) + $forward
    }
    $log = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($log)
    $offset = if (Test-Path -LiteralPath $log -PathType Leaf) { (Get-Item -LiteralPath $log).Length } else { 0 }
    $quoted = foreach ($item in $arguments) { ConvertTo-ProbeArgument $item }
    Write-Host "PC probe log: $log"
    $child = Start-Process -FilePath $python -ArgumentList $quoted -WorkingDirectory $root -Verb RunAs -WindowStyle Hidden -PassThru
    try {
        # Stream only new lines. Also drain the last lines when the process exits.
        $reader = $null
        do {
            $done = $child.WaitForExit(200)
            if (!$reader -and (Test-Path -LiteralPath $log -PathType Leaf)) {
                $file = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite')
                if ($file.Length -ge $offset) { $file.Position = $offset }
                $reader = [IO.StreamReader]::new($file, [Text.Encoding]::UTF8)
            }
            if ($reader) {
                while ($null -ne ($line = $reader.ReadLine())) { Write-Output $line }
            }
        } until ($done)
        if ($null -eq $child.ExitCode) { throw "Unable to read the PC probe exit code." }
        exit $child.ExitCode
    }
    finally {
        if ($reader) { $reader.Dispose() }
        $child.Dispose()
    }
}
finally {
    Pop-Location
}
