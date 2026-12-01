# Construye dist\Audioguias.exe (un solo archivo, sin consola).
# Uso:  .\build.ps1                              (python del PATH)
#       .\build.ps1 -Python .venv\Scripts\python.exe
param([string]$Python = "python")
# Sin "Stop": PyInstaller escribe su registro en stderr y PowerShell 5.1 lo tomaria como error
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

& $Python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name Audioguias `
    --icon recursos\icono.ico `
    --add-data "VERSION;." `
    --add-data "recursos;recursos" `
    --collect-binaries ctranslate2 `
    --exclude-module flask `
    --exclude-module tkinter `
    audioguias_app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller fallo" }

$exe = Get-Item dist\Audioguias.exe
"{0}  {1:N1} MB" -f $exe.FullName, ($exe.Length / 1MB)
