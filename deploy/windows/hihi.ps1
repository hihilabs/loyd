# Loyd for Windows: click the shortcut, get a Loyd. (2026-12-21)
# Same as deploy/desktop/hihi (Ubuntu), for Docker Desktop on Windows 10/11.
# First run: checks Docker Desktop, downloads Loyd, makes his .env (own token), starts him.
# NVIDIA cards run the model in Docker; AMD Radeon and Intel Arc cards through Ollama for Windows.
# After that: a menu to talk to Loyd, check on him, update, connect, stop, start, join the hive.
# Works in Windows PowerShell 5.1 and PowerShell 7.

$ErrorActionPreference = 'Continue'
$HiHome  = Join-Path $env:LOCALAPPDATA 'HiHi'
$LoydDir = Join-Path $HiHome 'loyd'
$Stack   = Join-Path $LoydDir 'deploy\standalone'
$EnvFile = Join-Path $Stack '.env'
$Branch  = 'release'     # the newest release tag; 'main' or another branch to follow that instead
$BranchFile = Join-Path $HiHome 'branch.txt'
if (Test-Path $BranchFile) { $Branch = (Get-Content $BranchFile -Raw).Trim() }
if ($env:HIHI_BRANCH) { $Branch = $env:HIHI_BRANCH }

function Say($m)  { Write-Host '> ' -ForegroundColor Cyan -NoNewline; Write-Host $m }
function Ok($m)   { Write-Host 'v ' -ForegroundColor Green -NoNewline; Write-Host $m }
function Warn($m) { Write-Host '! ' -ForegroundColor Yellow -NoNewline; Write-Host $m }
function Bad($m)  { Write-Host 'x ' -ForegroundColor Red -NoNewline; Write-Host $m }
function Ask($q)  { $a = Read-Host "? $q [y/N]"; return ($a -match '^[Yy]') }
function Pause-HiHi { [void](Read-Host 'Press Enter to go on') }

function Show-Logo {
  Clear-Host
  Write-Host ''
  # The logo, as on the app and the window: l, y and d pink, the o blue with a white eye.
  # Made from character codes, so Windows PowerShell 5.1 reads this file right without a BOM.
  $f = [string][char]0x2588; $t = [string][char]0x2580; $b = [string][char]0x2584
  $L  = '##', '##', '##', '##', '##', '  '
  $OL = '   ', ' _#', '## ', '## ', ' ^#', '   '
  $OM = '  ', '##', '__', '^^', '##', '  '          # rows 2 and 3 are the eye
  $OR = '   ', '#_ ', ' ##', ' ##', '#^ ', '   '
  $Y  = '        ', '##    ##', '##    ##', '^#_  _#^', '  ^##^  ', '__#^    '
  $D  = '      ##', ' _######', '##    ##', '##    ##', ' ^######', '        '
  $px = { param($s) $s.Replace('#', $f).Replace('^', $t).Replace('_', $b) }
  for ($i = 0; $i -lt 6; $i++) {
    $eye = if ($i -eq 2 -or $i -eq 3) { 'White' } else { 'Cyan' }
    Write-Host ('  ' + (& $px $L[$i]) + '  ') -NoNewline -ForegroundColor Magenta
    Write-Host (& $px $OL[$i]) -NoNewline -ForegroundColor Cyan
    Write-Host (& $px $OM[$i]) -NoNewline -ForegroundColor $eye
    Write-Host (& $px $OR[$i]) -NoNewline -ForegroundColor Cyan
    Write-Host ('  ' + (& $px $Y[$i]) + '  ' + (& $px $D[$i])) -NoNewline -ForegroundColor Magenta
    if ($i -eq 5) { Write-Host '   on your own box' -ForegroundColor DarkGray } else { Write-Host '' }
  }
  Write-Host ''
}

# ── .env helpers: UTF-8 without a BOM and \n line ends, which Docker Compose reads ──
function Read-EnvLines { if (Test-Path $EnvFile) { return @(Get-Content $EnvFile) } else { return @() } }
function Write-EnvLines($lines) {
  [IO.File]::WriteAllText($EnvFile, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
}
function Get-EnvValue($key) {
  $hit = Read-EnvLines | Where-Object { $_ -like "$key=*" } | Select-Object -Last 1
  if ($hit) { return $hit.Substring($key.Length + 1) } else { return '' }
}
function Set-EnvValue($key, $value) {
  $lines = @(Read-EnvLines | Where-Object { $_ -notlike "$key=*" }) + "$key=$value"
  Write-EnvLines $lines
}
function Remove-EnvValue($key) { Write-EnvLines @(Read-EnvLines | Where-Object { $_ -notlike "$key=*" }) }

# Docker Compose in the stack folder. Quick looks get no console input: some Compose
# versions keep reading it after `exec -T` ends (seen on Ubuntu, 2026-12-21).
function Compose { Push-Location $Stack; try { & docker compose @args } finally { Pop-Location } }
function ComposeQuiet { Push-Location $Stack; try { $null | & docker compose @args 2>$null } finally { Pop-Location } }

function Test-Docker { $null = & docker info 2>$null; return ($LASTEXITCODE -eq 0) }

function Need-Docker {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Warn "Docker Desktop isn't installed."
    if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Ask 'Install Docker Desktop now (winget install Docker.DockerDesktop)?')) {
      winget install -e --id Docker.DockerDesktop --accept-source-agreements
      Say 'When it finishes: restart Windows if it asks, open Docker Desktop once, then click Loyd again.'
    } else {
      Bad 'Loyd needs Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/'
    }
    return $false
  }
  if (-not (Test-Docker)) {
    $exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (Test-Path $exe) {
      Say 'Starting Docker Desktop (this can take a minute)...'
      Start-Process $exe
      for ($i = 0; $i -lt 60; $i++) { Start-Sleep -Seconds 3; if (Test-Docker) { break } }
    }
    if (-not (Test-Docker)) { Bad 'Docker Desktop is not running. Open it, wait until it says running, then try again.'; return $false }
  }
  $null = & docker compose version 2>$null
  if ($LASTEXITCODE -ne 0) { Bad "This Docker has no 'docker compose'. Update Docker Desktop."; return $false }
  Ok 'Docker is ready.'
  return $true
}

function Get-NewestRelease {
  # The newest release tag (v1.2 or v1.2.3), or $null. Release candidates and other tags are left out.
  try { $tags = Invoke-RestMethod -UseBasicParsing -Uri 'https://api.github.com/repos/hihilabs/loyd/tags?per_page=100' }
  catch { return $null }
  $v = @($tags | Where-Object { $_.name -match '^v\d+\.\d+(\.\d+)?$' } |
         Sort-Object { [version]($_.name.Substring(1)) } -Descending)
  if ($v.Count) { return $v[0].name }
  return $null
}

function Get-LoydCode {
  # Downloads a release (or the branch) as a zip: no git needed. Keeps .env, data, models and ssh.
  $zip = Join-Path $env:TEMP 'hihi-loyd.zip'
  $tmp = Join-Path $env:TEMP 'hihi-loyd'
  $ref = "refs/heads/$Branch"; $name = $Branch
  if ($Branch -eq 'release') {
    $name = Get-NewestRelease
    if (-not $name) { $name = 'main'; $ref = 'refs/heads/main'; Warn "Couldn't find a Loyd release, so this is main." }
    else { $ref = "refs/tags/$name" }
  }
  Say "Getting Loyd ($name)..."
  try {
    Invoke-WebRequest -UseBasicParsing -Uri "https://codeload.github.com/hihilabs/loyd/zip/$ref" -OutFile $zip
  } catch { Bad "Couldn't download Loyd: $($_.Exception.Message)"; return $false }
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
  Expand-Archive -Path $zip -DestinationPath $tmp -Force
  $src = Get-ChildItem $tmp -Directory | Select-Object -First 1
  New-Item -ItemType Directory -Force -Path $LoydDir | Out-Null
  $keep = @('.env', 'data', 'models', 'ssh')
  Get-ChildItem $src.FullName -Force | ForEach-Object {
    if ($_.Name -eq 'deploy') {
      Copy-Item $_.FullName -Destination $LoydDir -Recurse -Force -Exclude $keep
    } else {
      Copy-Item $_.FullName -Destination $LoydDir -Recurse -Force
    }
  }
  Remove-Item $zip -Force; Remove-Item $tmp -Recurse -Force
  return $true
}

function Find-FreePort {
  $p = 8848
  while (Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue) { $p++ }
  return $p
}

# ── graphics card ──
# Docker Desktop gives containers NVIDIA cards only. For an AMD Radeon or Intel Arc card,
# Loyd uses Ollama for Windows (it runs outside Docker and uses the card through ROCm or
# Vulkan), and Loyd's container talks to it at host.docker.internal:11434.
function Get-Card {
  if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $n = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1)
    if ($n) { return @{ Kind = 'nvidia'; Name = "$n".Trim() } }
  }
  $names = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
  # Cards, not the graphics built into most CPUs ("AMD Radeon(TM) Graphics", "Intel(R) UHD").
  $hit = $names | Where-Object { $_ -match 'Radeon.*\b(RX|PRO|VII)\b' -or $_ -match '\bArc\b' } | Select-Object -First 1
  if ($hit) { return @{ Kind = 'windows'; Name = ($hit -replace '\((R|TM)\)', '').Trim() } }
  return @{ Kind = 'cpu'; Name = '' }
}

function Find-Ollama {
  $c = Get-Command ollama -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  $p = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
  if (Test-Path $p) { return $p }
  return $null
}

function Test-WindowsOllama {
  try { $null = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 3; return $true } catch { return $false }
}

function Start-WindowsOllama {
  if (Test-WindowsOllama) { return $true }
  $exe = Find-Ollama
  if (-not $exe) { return $false }
  Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden
  for ($i = 0; $i -lt 20; $i++) { Start-Sleep -Seconds 1; if (Test-WindowsOllama) { return $true } }
  return $false
}

function Use-Card($card) {
  # Points .env at the card (or the CPU). Returns $false if the card can't be used yet.
  switch ($card.Kind) {
    'nvidia' {
      Set-EnvValue 'COMPOSE_FILE' 'docker-compose.yml;compose.gpu.yml'   # ';' on Windows
      Set-EnvValue 'COMPOSE_PROFILES' (Add-Profile (Get-EnvValue 'COMPOSE_PROFILES') 'ollama')
      Set-EnvValue 'OLLAMA_URL' 'http://ollama:11434'
    }
    'windows' {
      Say "Docker Desktop can only lend NVIDIA cards to Loyd, so he'll use your $($card.Name) through Ollama for Windows."
      if (-not (Find-Ollama)) {
        if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Ask 'Install Ollama for Windows now (winget install Ollama.Ollama)?')) {
          winget install -e --id Ollama.Ollama --accept-source-agreements | Out-Host
        }
      }
      if (-not (Start-WindowsOllama)) { Warn "Ollama for Windows isn't running, so Loyd uses the CPU for now. Pick 4 (Update) later to try again."; return $false }
      if (Test-Path $EnvFile) { $null = ComposeQuiet --profile ollama rm -sf ollama model-pull }   # its Ollama container, if any
      Remove-EnvValue 'COMPOSE_FILE'
      Set-EnvValue 'COMPOSE_PROFILES' (Remove-Profile (Get-EnvValue 'COMPOSE_PROFILES') 'ollama')   # no Ollama container
      Set-EnvValue 'OLLAMA_URL' 'http://host.docker.internal:11434'
      $m = Get-EnvValue 'OLLAMA_AI_MODEL'
      Say "Downloading Loyd's model ($m, about 3 GB) into Ollama for Windows..."
      & (Find-Ollama) pull $m | Out-Host
    }
    default {
      Remove-EnvValue 'COMPOSE_FILE'
      Set-EnvValue 'COMPOSE_PROFILES' (Add-Profile (Get-EnvValue 'COMPOSE_PROFILES') 'ollama')
      Set-EnvValue 'OLLAMA_URL' 'http://ollama:11434'
    }
  }
  Set-EnvValue 'LOYD_GPU' $card.Kind
  if ($card.Name) { Set-EnvValue 'LOYD_GPU_NAME' $card.Name } else { Remove-EnvValue 'LOYD_GPU_NAME' }
  return $true
}

function Add-Profile($prof, $p) { $l = @($prof -split ',' | Where-Object { $_ }); if ($l -notcontains $p) { $l = @($p) + $l }; return ($l -join ',') }
function Remove-Profile($prof, $p) { return ((@($prof -split ',' | Where-Object { $_ -and $_ -ne $p })) -join ',') }

function Get-GpuNow {
  $k = Get-EnvValue 'LOYD_GPU'
  if (-not $k) { if (Get-EnvValue 'COMPOSE_FILE') { $k = 'nvidia' } else { $k = 'cpu' } }
  return $k
}

function Backup-Brain {
  # Before any update: a checked copy of his memory in data\backups (brainfile.py). No copy, no
  # update. In his running container (it may be writing), else in a one-off one from the same image.
  if (-not (Test-Path (Join-Path $Stack 'data\brain.db'))) { return $true }
  $out = ComposeQuiet exec -T loyd python localbrain.py backup before-update
  if ($LASTEXITCODE -ne 0 -or -not $out) { $out = ComposeQuiet run --rm --no-deps -T loyd python localbrain.py backup before-update }
  $out = "$out".Trim()
  if ($LASTEXITCODE -eq 0 -and $out -match '/backups/') { Ok "Memory backed up: data\backups\$(Split-Path $out -Leaf)"; return $true }
  Bad "Couldn't back up his memory, so nothing was updated. Pick 5 to see the logs."
  return $false
}

function Update-Card {
  # On Update: offer a card that wasn't there (or usable) before.
  $card = Get-Card; $was = Get-GpuNow
  if ($card.Kind -eq $was) { if (-not (Get-EnvValue 'LOYD_GPU')) { Set-EnvValue 'LOYD_GPU' $was }; return }
  if ((Get-EnvValue 'LOYD_GPU_SKIP') -eq $card.Kind) { return }
  if ($card.Kind -eq 'cpu') { return }   # a card that went away: Docker will say so
  if (Ask "This computer can now use the $($card.Name) for Loyd's model. Switch to it?") {
    if (Use-Card $card) { Remove-EnvValue 'LOYD_GPU_SKIP'; Ok "Switched to the $($card.Name)." }
  } else { Set-EnvValue 'LOYD_GPU_SKIP' $card.Kind; Say "Staying as is. Loyd won't ask again for this." }
}

function Test-LoydSeesOllama {
  $null = ComposeQuiet exec -T loyd python -c "import urllib.request;urllib.request.urlopen('http://host.docker.internal:11434/api/version',timeout=3)"
  return ($LASTEXITCODE -eq 0)
}

function New-LoydEnv {
  $bytes = New-Object byte[] 24
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $token = ($bytes | ForEach-Object { $_.ToString('x2') }) -join ''
  $port = Find-FreePort
  if ($port -ne 8848) { Say "Port 8848 is taken, so Loyd listens on $port." }
  $lines = Get-Content (Join-Path $Stack 'env.example') | ForEach-Object {
    if ($_ -eq 'LOYD_MCP_TOKENS=owner:o:CHANGE_ME') { "LOYD_MCP_TOKENS=owner:o:$token" }
    elseif ($_ -eq 'LOYD_PORT=8848') { "LOYD_PORT=$port" }
    else { $_ }
  }
  $token = $null
  Write-EnvLines $lines
  $card = Get-Card
  switch ($card.Kind) {
    'nvidia'  { Ok "Found $($card.Name). Loyd's model will use it." }
    'windows' { }
    default   { Say "No graphics card Loyd can use: his model runs on the CPU (slower, same answers)." }
  }
  if (-not (Use-Card $card)) { $null = Use-Card @{ Kind = 'cpu'; Name = '' } }
  New-Item -ItemType Directory -Force -Path (Join-Path $Stack 'data\notes'), (Join-Path $Stack 'models'), (Join-Path $Stack 'ssh') | Out-Null
}

function Wait-Healthy {
  for ($i = 0; $i -lt 30; $i++) {
    $null = ComposeQuiet exec -T loyd python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8848/healthz',timeout=3)"
    if ($LASTEXITCODE -eq 0) { return $true }
    Start-Sleep -Seconds 2
  }
  return $false
}

function Install-Loyd {
  if (-not (Test-Path (Join-Path $Stack 'docker-compose.yml'))) { if (-not (Get-LoydCode)) { return $false } }
  if (-not (Test-Path $EnvFile)) { New-LoydEnv }
  Say "Starting Loyd (the first start downloads his model, about 3 GB)..."
  Compose up -d --build
  if ($LASTEXITCODE -ne 0 -and (Get-EnvValue 'COMPOSE_FILE')) {
    Warn "Docker couldn't give the model the GPU. Trying the CPU instead."
    $null = Use-Card @{ Kind = 'cpu'; Name = '' }
    Compose up -d --build
  }
  if (Wait-Healthy) {
    Ok 'Loyd is up.'
    if ((Get-GpuNow) -eq 'windows' -and -not (Test-LoydSeesOllama)) {
      Warn "Loyd can't reach Ollama for Windows yet. The how-to has the fix (AMD or Intel card on Windows)."
    }
    return $true
  }
  Bad 'Loyd did not answer. Pick 5 in the menu to see the logs.'
  return $false
}

# ── one look per screen ──
$script:PsAll = @()
function Look { $script:PsAll = @(ComposeQuiet ps -a --format '{{.Service}}|{{.State}}|{{.Status}}' | Where-Object { $_ }) }
function Test-Running($svc) { return [bool]($script:PsAll | Where-Object { $_ -like "$svc|running|*" }) }

function Show-Status {
  Write-Host 'Checking on Loyd...' -ForegroundColor DarkGray
  Look
  if ($script:PsAll.Count -eq 0) { Warn "Docker didn't answer." }
  foreach ($row in $script:PsAll) { $f = $row.Split('|'); Write-Host ('  {0,-11} {1}' -f $f[0], $f[2]) }
  $m = Get-EnvValue 'OLLAMA_AI_MODEL'
  if ((Get-GpuNow) -eq 'windows') {
    if (Test-WindowsOllama) { Ok "Model $m runs in Ollama for Windows." }
    else { Warn "Ollama for Windows isn't running: open it from the Start Menu, then Loyd can answer." }
  } elseif (Test-Running 'ollama') {
    $okFile = Join-Path $HiHome '.model-ok'
    $have = (Test-Path $okFile) -and ((Get-Content $okFile -Raw).Trim() -eq $m)
    if (-not $have) {
      $list = ComposeQuiet exec -T ollama ollama list
      if ($list -match ('(?m)^' + [regex]::Escape(($m -split ':')[0]))) { Set-Content $okFile $m; $have = $true }
    }
    if ($have) { Ok "Model $m is downloaded." } else { Warn "Model $m is still downloading: chat works once it's done." }
  }
  $gk = Get-GpuNow; $gn = Get-EnvValue 'LOYD_GPU_NAME'
  switch ($gk) {
    'nvidia'  { if ($gn) { Ok "Running on the $gn." } else { Ok 'Running on the graphics card.' } }
    'windows' { Ok "Running on the $gn through Ollama for Windows." }
    default   { Say 'Running on the CPU.' }
  }
  $hn = Get-EnvValue 'LOYD_HIVE_NAME'
  if ($hn -and (Test-Running 'hive')) { Ok "In the Hi Hi hive as $hn." }
  elseif ($hn) { Warn "Set up for the Hi Hi hive as $hn, but not checked in (pick 8)." }
  $p = Get-EnvValue 'LOYD_PORT'; if (-not $p) { $p = 8848 }
  Say "MCP: http://127.0.0.1:$p/mcp/"
  Say "Memory: $Stack\data\brain.db"
}

function Show-Connect {
  $p = Get-EnvValue 'LOYD_PORT'; if (-not $p) { $p = 8848 }
  Write-Host ''
  Write-Host '  Connect opencode, VS Code, Claude Code or Claude Desktop to Loyd:'
  Write-Host "    address  http://127.0.0.1:$p/mcp/"
  Write-Host '    header   Authorization: Bearer <your token>'
  Write-Host ''
  Write-Host '  Your token is the part after "owner:o:" in:'
  Write-Host "    $EnvFile"
  Write-Host '  Keep it like a password. More: deploy\standalone\README.md'
}

function Join-Hive {
  Write-Host ''
  Write-Host '  Joining the Hi Hi hive lets Hi Hi send this Loyd work (from your phone too), and'
  Write-Host '  shows this computer in the hive. He keeps his own memory and model.'
  Write-Host '  1. In Hi Hi, add this machine as a worker. Your own: Workers, add a machine.'
  Write-Host "     Someone else's: Your access, Lend my GPU (only that project's shared work)."
  Write-Host '  2. From the config block Hi Hi shows, give me WORKER_NAME and HIHI_WORKER_KEY.'
  Write-Host ''
  $name = Read-Host 'WORKER_NAME'
  if ($name -notmatch '^[A-Za-z0-9._-]{2,64}$') { Bad "That name doesn't look right."; return }
  $sec = Read-Host 'HIHI_WORKER_KEY (hidden)' -AsSecureString
  $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
  try { $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
  if ($key -notmatch '^[A-Fa-f0-9]{32,128}$') { $key = $null; Bad "That key doesn't look right (it's a long hex string)."; return }
  Set-EnvValue 'LOYD_HIVE_URL' 'https://hihilabs.xyz/workers'
  Set-EnvValue 'LOYD_HIVE_NAME' $name
  Set-EnvValue 'LOYD_HIVE_KEY' $key; $key = $null
  $gpu = Get-EnvValue 'LOYD_GPU_NAME'
  if ((Get-GpuNow) -ne 'cpu' -and $gpu) { Set-EnvValue 'LOYD_HIVE_GPU' $gpu } else { Remove-EnvValue 'LOYD_HIVE_GPU' }
  $prof = Get-EnvValue 'COMPOSE_PROFILES'
  if ((",$prof,") -notlike '*,hive,*') { if ($prof) { Set-EnvValue 'COMPOSE_PROFILES' "$prof,hive" } else { Set-EnvValue 'COMPOSE_PROFILES' 'hive' } }
  Say 'Starting the hive link...'
  $null = ComposeQuiet up -d hive
  for ($i = 0; $i -lt 20; $i++) {
    $logs = (ComposeQuiet logs hive) -join "`n"
    if ($logs -match 'checked in with Hi Hi') { Ok "Checked in with Hi Hi as $name."; return }
    if ($logs -match 'heartbeat refused') { Bad 'Hi Hi refused the name or key. Pick 8 to try again.'; return }
    Start-Sleep -Seconds 1
  }
  Warn 'No check-in yet. Pick 5 to watch the logs.'
}

function Leave-Hive {
  if (-not (Ask "Leave the Hi Hi hive? This computer stops taking Hi Hi's work; Loyd and his memory stay.")) { return }
  $null = ComposeQuiet stop hive; $null = ComposeQuiet rm -f hive
  $prof = ((Get-EnvValue 'COMPOSE_PROFILES') -split ',' | Where-Object { $_ -and $_ -ne 'hive' }) -join ','
  Set-EnvValue 'COMPOSE_PROFILES' $prof
  foreach ($k in 'LOYD_HIVE_KEY', 'LOYD_HIVE_NAME', 'LOYD_HIVE_URL', 'LOYD_HIVE_GPU') { Remove-EnvValue $k }
  Ok 'Left the hive. In Hi Hi, press Stop lending or remove the machine so its key stops working.'
}

function Show-Menu {
  while ($true) {
    Show-Logo
    Show-Status
    Write-Host ''
    Write-Host '  1  Talk to Loyd'
    Write-Host '  2  Ask Loyd one thing'
    Write-Host '  3  How to connect your Claude or opencode'
    Write-Host '  4  Update Loyd'
    Write-Host '  5  Watch the logs'
    Write-Host '  6  Stop Loyd'
    Write-Host '  7  Start Loyd'
    if (Get-EnvValue 'LOYD_HIVE_NAME') { Write-Host '  8  Leave the Hi Hi hive' } else { Write-Host '  8  Join the Hi Hi hive' }
    Write-Host '  q  Close'
    Write-Host ''
    $k = Read-Host 'Pick one'
    switch ($k) {
      '1' { Compose exec loyd loyd; Pause-HiHi }
      '2' { $q = Read-Host 'Ask'; if ($q) { Compose exec loyd loyd $q }; Pause-HiHi }
      '3' { Show-Connect; Pause-HiHi }
      '4' { if ((Backup-Brain) -and (Get-LoydCode)) { Update-Card; Compose up -d --build; Ok 'Updated.' }; Pause-HiHi }
      '5' { Say 'Ctrl-C to go back.'; Compose logs -f --tail 50 }
      '6' { Compose stop; Ok "Stopped. His memory stays in $Stack\data."; Pause-HiHi }
      '7' { if ((Get-GpuNow) -eq 'windows') { $null = Start-WindowsOllama }; Compose up -d; Ok 'Started.'; Pause-HiHi }
      '8' { if (Get-EnvValue 'LOYD_HIVE_NAME') { Leave-Hive } else { Join-Hive }; Pause-HiHi }
      default { if ($k -eq 'q' -or $k -eq 'Q' -or $k -eq '') { return } }
    }
  }
}

Show-Logo
if (-not (Need-Docker)) { Pause-HiHi; return }
if ((Test-Path $EnvFile)) {
  Look
  if ($script:PsAll | Where-Object { $_ -like 'loyd|*' }) {
    if (-not (Test-Running 'loyd')) { Say 'Loyd is stopped. Starting him...'; $null = ComposeQuiet up -d }
    Show-Menu
    return
  }
}
Say 'First time here: setting up a Loyd of your own.'
if (Install-Loyd) { Ok 'Done. Next time, the Loyd shortcut opens the menu.' }
Pause-HiHi
Show-Menu
