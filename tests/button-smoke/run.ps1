# Windows PowerShell 2.0 compatible. Run in a 64-bit interactive session.
param([switch]$Manual)
$ErrorActionPreference = 'Stop'
if ([IntPtr]::Size -ne 8) { throw 'Use x64 PowerShell' }
$folder = Split-Path -Parent $MyInvocation.MyCommand.Path
if (Test-Path (Join-Path $folder 'dui70.dll')) { throw 'Remove the app-local DLL before running' }
$path = Join-Path ([Environment]::SystemDirectory) 'dui70.dll'
$sha = [Security.Cryptography.SHA256]::Create()
try { $digest = [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($path))).Replace('-', '') }
finally { $sha.Dispose() }
Write-Output "$path $((Get-Item $path).VersionInfo.FileVersion) $digest"
if ($digest -ne '98D21EFFF511E407336A226420701E82554DA01FA05661303836B6860D63749D') {
    throw 'Unreviewed image. Keep the version and hash for a new ABI profile.'
}
$exe = Join-Path $folder 'ButtonWin7.exe'
if ($Manual) { & $exe } else { & $exe --auto }
exit $LASTEXITCODE
