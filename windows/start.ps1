# Starts FreeShow, sets up the connection to the SpeechTranslator server inside it and exits.
# Started by "FreeShow mit Uebersetzung.bat".
param([int]$Port = 9222)
$ErrorActionPreference = "Stop"
$configPath = Join-Path $PSScriptRoot "config.json"
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Stop-WithError([string]$text) {
	Write-Host ""
	Write-Host $text -ForegroundColor Red
	Read-Host "Press Enter to close" | Out-Null
	exit 1
}

# --- Settings, asked for on first start ---

if (Test-Path $configPath) {
	$config = ConvertFrom-Json ([IO.File]::ReadAllText($configPath))
} else {
	Write-Host "First start: please enter the connection to the server."
	$config = [pscustomobject]@{
		backend_url   = (Read-Host "Server address (e.g. https://translate.example.com)").Trim()
		# Windows encrypts the key, only this user on this PC can read it
		key           = (Read-Host "FREESHOW_KEY (from the .env file on the server)").Trim() | ConvertTo-SecureString -AsPlainText -Force | ConvertFrom-SecureString
		freeshow_path = ""
	}
	[IO.File]::WriteAllText($configPath, (ConvertTo-Json $config), $utf8)
}

if ($config.backend_url -notmatch "^https?://") { Stop-WithError "backend_url in config.json must start with http:// or https://." }
$socketUrl = ($config.backend_url.TrimEnd("/") -replace "^http", "ws") + "/ws/freeshow"

try {
	$secureKey = ConvertTo-SecureString $config.key
	$key = (New-Object System.Net.NetworkCredential("", $secureKey)).Password
} catch { Stop-WithError "The stored key belongs to a different user or PC. Please delete config.json and start again." }

# --- Start FreeShow ---

function Get-FreeShowWindows {
	$client = New-Object System.Net.WebClient
	$client.Proxy = $null
	try { $targets = ConvertFrom-Json ($client.DownloadString("http://127.0.0.1:$Port/json/list")) }
	catch { return $null }
	$result = @()
	foreach ($target in $targets) {
		if ($target.type -eq "page" -and $target.url -like "*public/index.html*" -and $target.webSocketDebuggerUrl) { $result += $target }
	}
	return ,$result
}

if ($null -eq (Get-FreeShowWindows)) {
	if (Get-Process -Name "FreeShow" -ErrorAction SilentlyContinue) {
		Stop-WithError "FreeShow is already running, but without the connection option. Please close FreeShow completely and start this again."
	}

	$candidates = @($config.freeshow_path)
	if ($env:LOCALAPPDATA) { $candidates += "$env:LOCALAPPDATA\Programs\freeshow\FreeShow.exe" }
	if ($env:ProgramFiles) { $candidates += "$env:ProgramFiles\FreeShow\FreeShow.exe" }
	$exe = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
	if (-not $exe) { Stop-WithError "FreeShow.exe not found. Please enter its path in config.json under freeshow_path (write \ as \\)." }

	Write-Host "Starting FreeShow ..."
	Start-Process -FilePath $exe -ArgumentList "--remote-debugging-port=$Port"
}

# --- Set up the connection inside FreeShow ---

function Invoke-InWindow($target, [string]$expression) {
	$none = [Threading.CancellationToken]::None
	$socket = New-Object System.Net.WebSockets.ClientWebSocket
	$socket.Options.Proxy = $null
	try {
		if (-not $socket.ConnectAsync([Uri]$target.webSocketDebuggerUrl, $none).Wait(5000)) { return "not-ready" }

		$request = @{ id = 1; method = "Runtime.evaluate"; params = @{ expression = $expression; returnByValue = $true } }
		$bytes = $utf8.GetBytes((ConvertTo-Json $request -Depth 5 -Compress))
		$segment = New-Object 'System.ArraySegment[byte]' -ArgumentList @(,$bytes)
		$socket.SendAsync($segment, [Net.WebSockets.WebSocketMessageType]::Text, $true, $none).Wait(5000) | Out-Null

		$buffer = New-Object byte[] 65536
		$segment = New-Object 'System.ArraySegment[byte]' -ArgumentList @(,$buffer)
		$answer = $socket.ReceiveAsync($segment, $none)
		if (-not $answer.Wait(5000)) { return "not-ready" }
		return (ConvertFrom-Json $utf8.GetString($buffer, 0, $answer.Result.Count)).result.result.value
	} catch {
		return "not-ready" # window is still loading or was closed
	} finally {
		$socket.Dispose()
	}
}

$hookConfig = ConvertTo-Json -Compress @{ run = [guid]::NewGuid().ToString(); url = $socketUrl; key = $key }
$hook = [IO.File]::ReadAllText((Join-Path $PSScriptRoot "freeshow_hook.js")).Replace("__CONFIG__", $hookConfig)

# FreeShow opens its windows one after another, so keep covering all windows for a while
Write-Host "Setting up the connection to the translator ..."
$states = @()
$connectedSince = $null
$start = Get-Date
while (((Get-Date) - $start).TotalSeconds -lt 90) {
	Start-Sleep -Seconds 1
	$states = @()
	foreach ($window in (Get-FreeShowWindows)) { $states += Invoke-InWindow $window $hook }

	if ($states -contains "wrong-key") { Stop-WithError "The server rejected the key. Please delete config.json, start again and enter the correct key." }
	if ($states -contains "not-encrypted") { Stop-WithError "The server only allows encrypted connections. Please enter an https:// address in config.json." }
	if ($states.Count -and -not ($states | Where-Object { $_ -ne "connected" })) {
		if (-not $connectedSince) { $connectedSince = Get-Date }
		if (((Get-Date) - $connectedSince).TotalSeconds -ge 15) {
			Write-Host "Done, FreeShow is connected to the server." -ForegroundColor Green
			Start-Sleep -Seconds 2
			exit 0
		}
	} else { $connectedSince = $null }
}

if ($states -contains "connecting") {
	Stop-WithError "Cannot reach the server: $($config.backend_url)`nFreeShow keeps trying on its own. If the address is wrong, please correct it in config.json."
}
Stop-WithError "FreeShow did not respond. Please close FreeShow completely and start again."
