$ErrorActionPreference = 'Stop'

function Invoke-Checked {
    param([string] $Executable, [string[]] $Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE" }
}

function Copy-Directory {
    param([string] $Source, [string] $Destination)
    & robocopy $Source $Destination /E /NJH /NJS /NFL /NDL /NP /R:1 /W:1
    if ($LASTEXITCODE -ge 8) { throw "Could not copy $Source to $Destination" }
}

Push-Location $PSScriptRoot
try {
    $biu = Join-Path $PSScriptRoot '.runtime\biu'
    if (-not (Test-Path "$biu\dist\web\index.html") -or -not (Test-Path .runtime\fpcalc)) {
        & "$PSScriptRoot\setup.ps1"
    }
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    Invoke-Checked $python @('-m', 'pip', 'install', '-r', 'requirements.txt', 'pyinstaller==6.22.3')

    $runtimeWork = Join-Path $PSScriptRoot '.runtime\windows-prod'
    New-Item -ItemType Directory -Path $runtimeWork -Force | Out-Null
    Copy-Item -LiteralPath "$biu\package.json", "$biu\pnpm-lock.yaml" -Destination $runtimeWork
    $previousStrict = $env:npm_config_engine_strict
    try {
        $env:npm_config_engine_strict = 'false'
        Invoke-Checked pnpm @('--dir', $runtimeWork, 'install', '--prod', '--frozen-lockfile', '--ignore-scripts', '--config.node-linker=hoisted')
    }
    finally { $env:npm_config_engine_strict = $previousStrict }

    $sevenZip = Get-ChildItem "$biu\node_modules\.pnpm" -Directory -Filter '7zip-bin@*' |
        ForEach-Object { Join-Path $_.FullName 'node_modules\7zip-bin\win\x64\7za.exe' } |
        Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $sevenZip) { throw '7-Zip was not found in the Biu build dependencies.' }
    $nsisVersion = 'nsis-3.0.4.1'
    $nsis = Join-Path $PSScriptRoot ".runtime\$nsisVersion"
    $compiler = Join-Path $nsis 'Bin\makensis.exe'
    if (-not (Test-Path -LiteralPath $compiler)) {
        $archive = "$nsis.7z"
        if (-not (Test-Path -LiteralPath $archive)) {
            Invoke-WebRequest "https://github.com/electron-userland/electron-builder-binaries/releases/download/$nsisVersion/$nsisVersion.7z" `
                -OutFile $archive -TimeoutSec 90
        }
        $knownHash = '54A3228B361D98D749396A511B3E2DAE5E250FEF81BD83F68AB017A4C8A585E50FD2973DDE22A5580A0FF38DD596B6A3F181B5F42567D23F9D0A8FE1511CFDF9'
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA512).Hash -ine $knownHash) { throw 'NSIS checksum mismatch.' }
        Invoke-Checked $sevenZip @('x', '-y', "-o$nsis", $archive)
    }

    $distRoot = Join-Path $PSScriptRoot 'dist'
    $versionLine = Select-String -LiteralPath "$PSScriptRoot\windows\version.txt" -Pattern "StringStruct\('ProductVersion', '([\d.]+)'\)"
    if (-not $versionLine) { throw 'Could not read the Windows package version.' }
    $dist = Join-Path $distRoot $versionLine.Matches[0].Groups[1].Value
    $bundle = Join-Path $dist 'CloudMusicBiu'
    foreach ($target in @($distRoot, $dist, $bundle)) {
        $existing = Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        if ($existing -and ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "The build output is a redirect: $target"
        }
    }
    $work = Join-Path $PSScriptRoot '.runtime\windows-build'
    New-Item -ItemType Directory -Path $work -Force | Out-Null
    $icon = Join-Path $work 'app.ico'
    & "$PSScriptRoot\windows\make-icon.ps1" -OutputPath $icon
    Invoke-Checked $python @('-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--noupx',
        '--name', 'CloudMusicBiu', '--distpath', $dist, '--workpath', "$work\pyinstaller", '--specpath', $work,
        '--collect-submodules', 'winrt',
        '--icon', $icon, '--version-file', "$PSScriptRoot\windows\version.txt", 'main.py')

    $runtime = Join-Path $bundle 'runtime'
    $electron = Join-Path $runtime 'biu'
    $app = Join-Path $electron 'resources\app'
    New-Item -ItemType Directory -Path "$electron\resources\electron\ffmpeg", $app -Force | Out-Null
    Copy-Item -LiteralPath $icon -Destination $runtime
    Copy-Item -LiteralPath README.md -Destination $bundle
    $fpcalc = Get-ChildItem .runtime\fpcalc -Filter fpcalc.exe -Recurse | Select-Object -First 1
    if (-not $fpcalc) { throw 'Chromaprint was not found. Run setup.ps1.' }
    New-Item -ItemType Directory -Path "$runtime\fpcalc" -Force | Out-Null
    Copy-Item -LiteralPath $fpcalc.FullName -Destination "$runtime\fpcalc\fpcalc.exe"
    if (Test-Path .runtime\capture.exe) { Copy-Item -LiteralPath .runtime\capture.exe -Destination $runtime }

    Copy-Directory "$biu\node_modules\electron\dist" $electron
    Copy-Directory "$biu\.electron" "$app\.electron"
    Copy-Directory "$biu\.electron\icons" "$electron\resources\.electron\icons"
    Copy-Directory "$biu\dist\web" "$app\dist\web"
    Invoke-Checked node @("$PSScriptRoot\windows\copy-biu-dependencies.mjs", "$app\.electron\main.mjs",
        "$runtimeWork\node_modules", "$app\node_modules")
    Copy-Item -LiteralPath "$biu\electron\ffmpeg\ffmpeg.exe" -Destination "$electron\resources\electron\ffmpeg"
    Copy-Item -LiteralPath "$biu\LICENSE" -Destination "$app\LICENSE"
    '{"name":"biu-playlist-player","version":"1.16.0","private":true,"type":"module","main":".electron/main.mjs"}' |
        Set-Content -LiteralPath "$app\package.json" -Encoding Ascii
    $installer = Join-Path $dist 'BiuPlaylist-Setup-x64.exe'
    Invoke-Checked $compiler @('/V2', '/INPUTCHARSET', 'UTF8', "/DAPP_FILES=$bundle", "/DPACKAGE_OUT=$installer",
        "$PSScriptRoot\windows\installer.nsi")
    Get-Item -LiteralPath $installer, "$bundle\CloudMusicBiu.exe" | Select-Object FullName, Length
}
finally { Pop-Location }
