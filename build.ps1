$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with code $LASTEXITCODE" }
}
Invoke-Checked "python" @("-m", "venv", ".build-env")
$python = Join-Path $PSScriptRoot ".build-env\Scripts\python.exe"
Invoke-Checked $python @("-m", "pip", "install", "pywin32==312", "pyinstaller==6.22.3")
Invoke-Checked "dotnet" @("build", "probe\CpuReader.csproj", "-c", "Release")
$reader = "probe\bin\Release\net48"
if (!(Test-Path "$reader\LibreHardwareMonitorLib.dll")) { throw "Missing hardware library" }
$driver = Join-Path $PSScriptRoot "build\PawnIO_setup.exe"
New-Item -ItemType Directory -Force -Path (Split-Path $driver) | Out-Null
Invoke-WebRequest -Uri "https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe" -OutFile $driver
Invoke-Checked $python @("-c", "from pathlib import Path; from pawnio import verified; verified(Path('build/PawnIO_setup.exe'))")
$signature = Get-AuthenticodeSignature -LiteralPath $driver
if ($signature.Status -ne "Valid" -or $signature.SignerCertificate.Subject -notmatch 'CN=namazso\.eu(,|$)') {
    throw "Untrusted PawnIO installer: $($signature.Status) $($signature.SignerCertificate.Subject)"
}
Write-Host "Verified PawnIO 2.2.0 installer and publisher $($signature.SignerCertificate.Subject)"
Invoke-Checked $python @("-m", "unittest", "discover", "-v")
Invoke-Checked $python @("-m", "PyInstaller", "--clean", "--noconfirm", "--onefile", "--windowed",
    "--noupx", "--name", "CPU-Temp-Control", "--hidden-import", "win32timezone",
    "--add-data", "$driver;driver", "--add-data", "$reader;probe", "--add-data", "THIRD-PARTY.md;.", "desktop.py")
$exe = Join-Path $PSScriptRoot "dist\CPU-Temp-Control.exe"
$process = Start-Process -FilePath $exe -ArgumentList "--smoke-test" -PassThru
if (!$process.WaitForExit(60000)) {
    $process.Kill()
    throw "Desktop startup test timed out"
}
if ($process.ExitCode -ne 0) { throw "Desktop startup test failed" }
$hash = (Get-FileHash -Algorithm SHA256 -Path $exe).Hash.ToLowerInvariant()
Copy-Item THIRD-PARTY.md dist\THIRD-PARTY.md
"$hash  CPU-Temp-Control.exe" | Set-Content "$exe.sha256" -Encoding ascii
Write-Host "Verified $exe ($hash)"
