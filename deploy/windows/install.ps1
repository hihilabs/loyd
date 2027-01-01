# Puts Loyd on Windows: a Start Menu and Desktop shortcut that sets up and runs Loyd.
# Needs Docker Desktop (Loyd offers to install it). No admin rights needed for this step.
#
#   irm https://raw.githubusercontent.com/hihilabs/loyd/main/deploy/windows/install.ps1 | iex
#   Runs the newest Loyd release. To follow a branch instead (main, or a test branch):
#   $env:HIHI_BRANCH='<branch>'; irm .../<branch>/deploy/windows/install.ps1 | iex
$ErrorActionPreference = 'Stop'
$Branch = if ($env:HIHI_BRANCH) { $env:HIHI_BRANCH } else { 'release' }
$From = if ($Branch -eq 'release') { 'main' } else { $Branch }    # where the launcher itself comes from
$HiHome = Join-Path $env:LOCALAPPDATA 'HiHi'
New-Item -ItemType Directory -Force -Path $HiHome | Out-Null
Set-Content -Path (Join-Path $HiHome 'branch.txt') -Value $Branch

$script = Join-Path $HiHome 'hihi.ps1'
Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/hihilabs/loyd/$From/deploy/windows/hihi.ps1" -OutFile $script

$shell = New-Object -ComObject WScript.Shell
$places = @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))
foreach ($dir in $places) {
  Remove-Item -LiteralPath (Join-Path $dir 'Hi Hi.lnk') -ErrorAction SilentlyContinue   # its name before 2027-01-02
  $lnk = $shell.CreateShortcut((Join-Path $dir 'Loyd.lnk'))
  $lnk.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
  $lnk.Arguments = "-NoLogo -ExecutionPolicy Bypass -File `"$script`""
  $lnk.WorkingDirectory = $HiHome
  $lnk.Description = 'Set up, talk to and look after your own Loyd'
  $lnk.Save()
}
Write-Host 'v Loyd is in your Start Menu and on your Desktop. Click it to set up Loyd.' -ForegroundColor Green
