# Adds or removes the Flow Control desktop icon, Start Menu shortcut, and Windows sign-in item.
# Run through "Install Flow Control.cmd" from Windows Explorer or a regular terminal (not a sandboxed shell that redirects Startup).
param(
  [switch]$Remove,
  [switch]$NoLaunch,
  [string]$DesktopDir = [Environment]::GetFolderPath('Desktop'),
  [string]$ProgramsDir = [Environment]::GetFolderPath('Programs'),
  [string]$StartupDir = [Environment]::GetFolderPath('Startup'),
  [string]$Receipt = $(if ($env:FLOW_CONTROL_STATE) { Join-Path $env:FLOW_CONTROL_STATE 'flow-control-install.json' } else { Join-Path $HOME '.flow-control\flow-control-install.json' })
)
$ErrorActionPreference = 'Stop'
$desktop = Join-Path $DesktopDir 'Flow Control.lnk'
$startMenu = Join-Path $ProgramsDir 'Flow Control.lnk'
$startup = Join-Path $StartupDir 'Flow Control.lnk'

if ($Remove) {
  foreach ($link in $desktop, $startMenu, $startup) { if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link } }
  if (Test-Path -LiteralPath $Receipt) { Remove-Item -LiteralPath $Receipt }
  Write-Host 'Flow Control icon and auto-start removed.'
  exit 0
}

$pythonw = (Get-Command pythonw.exe -ErrorAction Stop).Source
$launch = Join-Path $PSScriptRoot 'launch.py'
$icon = Join-Path $PSScriptRoot 'flow-control.ico'
$shell = New-Object -ComObject WScript.Shell

function New-AppLink($path, $arguments) {
  $parent = Split-Path -Parent $path
  if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
  $link = $shell.CreateShortcut($path)
  $link.TargetPath = $pythonw
  $link.Arguments = $arguments
  $link.WorkingDirectory = $PSScriptRoot
  $link.IconLocation = "$icon,0"
  $link.Description = 'Flow Control: Google Flow accounts, sessions and work'
  $link.WindowStyle = 7
  $link.Save()
}

New-AppLink $desktop "`"$launch`""
New-AppLink $startMenu "`"$launch`""
New-AppLink $startup "`"$launch`" --background"

$parent = Split-Path -Parent $Receipt
if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
@{
  installed_at = (Get-Date).ToString('s')
  desktop_icon = (Test-Path -LiteralPath $desktop)
  start_menu_icon = (Test-Path -LiteralPath $startMenu)
  auto_start = (Test-Path -LiteralPath $startup)
  startup_folder = $StartupDir
  pythonw = $pythonw
} | ConvertTo-Json | Set-Content -LiteralPath $Receipt -Encoding UTF8

Write-Host 'Flow Control is installed: desktop + Start Menu icons + starts when you sign in to Windows.'
if (-not $NoLaunch) { Start-Process -FilePath $pythonw -ArgumentList "`"$launch`"" -WorkingDirectory $PSScriptRoot }
