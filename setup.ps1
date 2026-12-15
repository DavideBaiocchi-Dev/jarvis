# Installazione di Jarvis su un PC nuovo (Windows).
# Uso, da PowerShell nella cartella del progetto:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
#
# Fa: ambiente Python (.venv), dipendenze, collegamento "Jarvis" sul Desktop.
# Non installa Ollama ne l'estensione di Chrome: vedi README (sezioni "Cervello AI" e "Navigazione web").

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

Write-Host "1/3 Ambiente Python (.venv)..." -ForegroundColor Cyan
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -3.12 -m venv .venv
}

Write-Host "2/3 Dipendenze (la prima volta ci vuole qualche minuto)..." -ForegroundColor Cyan
& ".venv\Scripts\python.exe" -m pip install --upgrade pip -q
# requirements.lock: versioni esatte, cosi un aggiornamento di un pacchetto non rompe Jarvis
& ".venv\Scripts\python.exe" -m pip install -r requirements.lock -q

Write-Host "3/3 Collegamento Jarvis sul Desktop..." -ForegroundColor Cyan
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut("$env:USERPROFILE\Desktop\Jarvis.lnk")
$lnk.TargetPath = "$root\.venv\Scripts\pythonw.exe"
$lnk.Arguments = "`"$root\jarvis_tray.pyw`""
$lnk.WorkingDirectory = $root
$lnk.IconLocation = "$root\jarvis.ico"
$lnk.Description = "Jarvis, assistente vocale"
$lnk.Save()

Write-Host ""
Write-Host "Fatto. Avvia Jarvis dal collegamento sul Desktop." -ForegroundColor Green
Write-Host "Facoltativo: Ollama (cervello AI) -> winget install --id Ollama.Ollama -e ; poi: ollama pull qwen3:8b"
Write-Host "Facoltativo: vista dello schermo -> ollama pull qwen2.5vl:7b"
Write-Host "Facoltativo: Gmail, bot di Discord, Claude Code -> vedi il README (sezioni Gmail, Resoconto dei canali Discord, Jarvis fa lavorare Claude)"
if (-not (Test-Path "config.local.json")) {
    Write-Host "Facoltativo: copia config.local.example.json come config.local.json per il tuo nome e i tuoi programmi"
}
Write-Host "Facoltativo: estensione Chrome -> chrome://extensions, modalita sviluppatore, carica la cartella chrome-extension"
