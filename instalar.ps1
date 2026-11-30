# Instala (o reinstala) Audioguias en este equipo:
#   - descarga el .exe de la ultima Release de GitHub y comprueba su SHA-256
#   - lo deja en %LOCALAPPDATA%\Programs\Audioguias (no pide administrador)
#   - crea accesos directos en el escritorio y en el menu Inicio
# Uso, en PowerShell:
#   irm https://raw.githubusercontent.com/kevinsoler313askdiscovery-sudo/Audioguide_Generator/master/instalar.ps1 | iex
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$repo = "kevinsoler313askdiscovery-sudo/Audioguide_Generator"
$destino = Join-Path $env:LOCALAPPDATA "Programs\Audioguias"
$exe = Join-Path $destino "Audioguias.exe"

if (Get-Process -Name Audioguias -ErrorAction SilentlyContinue) {
    throw "Cierra Audioguias antes de instalar."
}

Write-Host "Consultando la ultima version..."
$rel = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ "User-Agent" = "Audioguias-instalador" }
$archivo = $rel.assets | Where-Object { $_.name -eq "Audioguias.exe" }
$sha = $rel.assets | Where-Object { $_.name -eq "Audioguias.exe.sha256" }
if (-not $archivo) { throw "La version $($rel.tag_name) no tiene Audioguias.exe." }

New-Item -ItemType Directory -Force -Path $destino | Out-Null
$temporal = "$exe.nuevo"
Write-Host "Descargando $($rel.tag_name) ($([math]::Round($archivo.size / 1MB, 1)) MB)..."
Invoke-WebRequest $archivo.browser_download_url -OutFile $temporal -UseBasicParsing -Headers @{ "User-Agent" = "Audioguias-instalador" }

if ($sha) {
    $esperado = (Invoke-RestMethod $sha.browser_download_url -Headers @{ "User-Agent" = "Audioguias-instalador" }).ToString().Trim().ToLower()
    $real = (Get-FileHash $temporal -Algorithm SHA256).Hash.ToLower()
    if ($real -ne $esperado) {
        Remove-Item $temporal -Force
        throw "La descarga no coincide con su SHA-256. Vuelve a intentarlo."
    }
}
Move-Item -Force $temporal $exe
Unblock-File $exe

$shell = New-Object -ComObject WScript.Shell
$carpetas = @([Environment]::GetFolderPath("Desktop"), (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"))
foreach ($carpeta in $carpetas) {
    $acceso = $shell.CreateShortcut((Join-Path $carpeta "Audioguias.lnk"))
    $acceso.TargetPath = $exe
    $acceso.WorkingDirectory = $destino
    $acceso.IconLocation = "$exe,0"
    $acceso.Save()
}

Write-Host "Instalado $($rel.tag_name) en $destino"
Start-Process $exe
