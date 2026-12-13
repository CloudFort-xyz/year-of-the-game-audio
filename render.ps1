# Renders the game's text cards into speech and pushes the mp3s to this repo. See README.md.
# Started by render.bat. Updates this repo first (so the script keeps itself current), fetches uv and
# ffmpeg into .tools\ when they aren't on the PATH, then runs render\render.py. Nothing is installed
# system-wide. Works in Windows PowerShell 5.1 and PowerShell 7.
param(
  # Only these packs (comma-separated pack ids).
  [string]$Pack = '',
  # Use this game repo checkout instead of the one kept in .work\.
  [string]$Game = '',
  # Only list what would be rendered.
  [switch]$DryRun,
  # Render at most this many clips (a quick try).
  [int]$Limit = 0,
  # Render every clip again.
  [switch]$Force,
  # Don't use the graphics card.
  [switch]$Cpu,
  # Rebuild the engines' Python environments.
  [switch]$Reinstall,
  # Commit but don't push.
  [switch]$NoPush,
  # Don't update the game repo checkout in .work\.
  [switch]$NoUpdate,
  # Internal: set when the script restarts itself after updating.
  [switch]$Updated
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}
Add-Type -AssemblyName System.IO.Compression.FileSystem

$here = $PSScriptRoot
$tools = Join-Path $here '.tools'
function Say([string]$text, [string]$color = 'Gray') { Write-Host $text -ForegroundColor $color }
function Fail([string]$text) { Say $text 'Red'; exit 1 }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail 'git is not installed: install it (e.g. "scoop install git"), sign in to GitHub, then run this again.' }

# ---- Keep this script current: pull this repo, and start again if the script itself changed.
if (-not $Updated) {
  $before = (Get-FileHash $PSCommandPath).Hash
  Say 'Updating the render tool...' 'Cyan'
  git -C $here pull --ff-only --quiet origin main
  if ($LASTEXITCODE -ne 0) { Say "Couldn't update (local changes or no network); carrying on with the copy here." 'Yellow' }
  elseif ((Get-FileHash $PSCommandPath).Hash -ne $before) {
    Say 'The script changed; starting the new one.' 'Cyan'
    $again = @{} + $PSBoundParameters
    $again['Updated'] = $true
    & $PSCommandPath @again
    exit $LASTEXITCODE
  }
}

# ---- Tools: uv (Python and packages) and ffmpeg (mp3), in .tools\ unless already on the PATH.
New-Item -ItemType Directory -Force -Path $tools | Out-Null
$env:PATH = "$tools;$env:PATH"

function Expand-One([string]$url, [string]$name) {
  $zipPath = Join-Path $tools 'download.zip'
  Say "  downloading $url"
  Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
  $zip = [IO.Compression.ZipFile]::OpenRead($zipPath)
  try {
    $entry = $zip.Entries | Where-Object { $_.Name -ieq $name } | Select-Object -First 1
    if (-not $entry) { Fail "$name is not in $url" }
    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $tools $name), $true)
  } finally { $zip.Dispose(); Remove-Item $zipPath -Force }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  Say 'Getting uv...' 'Cyan'
  Expand-One 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' 'uv.exe'
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  Say 'Getting ffmpeg...' 'Cyan'
  Expand-One 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' 'ffmpeg.exe'
}

# ---- Python environments and model weights stay inside this folder.
$env:UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'
$env:UV_CACHE_DIR = Join-Path $here '.cache\uv'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

$argv = @()
foreach ($p in ($Pack -split ',' | Where-Object { $_.Trim() })) { $argv += @('--pack', $p.Trim()) }
if ($Game) { $argv += @('--game', $Game) }
if ($DryRun) { $argv += '--dry-run' }
if ($Limit -gt 0) { $argv += @('--limit', "$Limit") }
if ($Force) { $argv += '--force' }
if ($Cpu) { $argv += '--cpu' }
if ($Reinstall) { $argv += '--reinstall' }
if ($NoPush) { $argv += '--no-push' }
if ($NoUpdate) { $argv += '--no-update' }

& uv run --quiet --no-project --python 3.12 (Join-Path $here 'render\render.py') @argv
exit $LASTEXITCODE
