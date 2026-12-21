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
Invoke-Checked $python @("-m", "unittest", "discover", "-v")
Invoke-Checked $python @("-m", "PyInstaller", "--clean", "--noconfirm", "--onefile", "--windowed",
    "--noupx", "--name", "CPU-Temp-Control", "--hidden-import", "win32timezone",
    "--add-data", "$reader;probe", "--add-data", "THIRD-PARTY.md;.", "desktop.py")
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
