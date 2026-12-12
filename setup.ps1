$ErrorActionPreference = 'Stop'
$BiuCommit = '7d499206f6b19876c2f2fd2a84580b1cee683101'
$FingerprintZip = 'chromaprint-fpcalc-1.6.2-windows-x86_64.zip'
$FingerprintHash = 'b74369726676670af3ab0eadff45f960cf969fdf4a87a971ba37eaf8d530e874'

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

    if (-not (Get-ChildItem .runtime/fpcalc -Filter fpcalc.exe -Recurse -ErrorAction SilentlyContinue)) {
        $archive = ".runtime/$FingerprintZip"
        if (-not (Test-Path -LiteralPath $archive)) {
            $download = "$archive.download"
            Invoke-WebRequest "https://github.com/acoustid/chromaprint/releases/download/v1.6.2/$FingerprintZip" `
                -OutFile $download -TimeoutSec 90
            if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ine $FingerprintHash) {
                throw 'Chromaprint checksum mismatch.'
            }
            Move-Item -LiteralPath $download -Destination $archive
        }
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ine $FingerprintHash) {
            throw 'Chromaprint checksum mismatch.'
        }
        Expand-Archive -LiteralPath $archive -DestinationPath .runtime/fpcalc -Force
    }
    $csc = Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    if (Test-Path $csc) {
        Invoke-Checked $csc @('/nologo', '/optimize+', '/platform:x64', '/out:.runtime\capture.exe', 'native\ProcessAudio.cs')
    }
    else {
        Write-Warning 'The .NET Framework compiler is unavailable. Process audio capture will be skipped.'
    }

    Write-Host 'Ready. Open start.cmd.'
}
finally {
    Pop-Location
}
