$ErrorActionPreference = 'Stop'
$BiuCommit = '7d499206f6b19876c2f2fd2a84580b1cee683101'

function Invoke-Checked {
    param([string] $Executable, [string[]] $Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE" }
}

Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory .runtime -Force | Out-Null
    if (-not (Test-Path .venv/Scripts/python.exe)) {
        Invoke-Checked python @('-m', 'venv', '.venv')
    }
    Invoke-Checked .\.venv\Scripts\python.exe @('-m', 'pip', 'install', '-r', 'requirements.txt')

    $repo = '.runtime/biu'
    if (-not (Test-Path "$repo/.git")) {
        New-Item -ItemType Directory $repo -Force | Out-Null
        Invoke-Checked git @('-C', $repo, 'init')
        Invoke-Checked git @('-C', $repo, 'remote', 'add', 'origin', 'https://github.com/wood3n/biu.git')
    }
    $head = & git -C $repo rev-parse --verify --quiet HEAD
    if ($head -ne $BiuCommit) {
        if ($head) { throw 'The local Biu source is at a different revision.' }
        Invoke-Checked git @('-C', $repo, 'fetch', '--depth=1', 'origin', $BiuCommit)
        Invoke-Checked git @('-C', $repo, 'checkout', '--detach', 'FETCH_HEAD')
    }
    Invoke-Checked .\.venv\Scripts\python.exe @('biu-overlay/apply.py')
    $oldEngine = $env:npm_config_engine_strict
    $oldHusky = $env:HUSKY
    $oldBridgeBuild = $env:CLOUDMUSIC_BRIDGE_BUILD
    try {
        $env:npm_config_engine_strict = 'false'
        $env:HUSKY = '0'
        $env:CLOUDMUSIC_BRIDGE_BUILD = '1'
        Invoke-Checked pnpm @('--dir', $repo, 'install', '--frozen-lockfile')
        Invoke-Checked pnpm @('--dir', $repo, 'build')
    }
    finally {
        $env:npm_config_engine_strict = $oldEngine
        $env:HUSKY = $oldHusky
        $env:CLOUDMUSIC_BRIDGE_BUILD = $oldBridgeBuild
    }

    Write-Host 'Ready. Open start.cmd.'
}
finally {
    Pop-Location
}
