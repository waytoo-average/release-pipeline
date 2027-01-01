#requires -Version 5.1
<#
Puts an app's release keys into its GitHub repo, once. The owner runs this; no key is printed or saved.

  .\set_keys.ps1 -App "D:\path\to\app repo"             everything, one question at a time
  .\set_keys.ps1 -App "D:\path\to\app repo" -Only play  one of: files, android, play, apple, sentry, cloud, check

  files    the settings files named in release/app.json (private_files)
  android  the signing key and its passwords file
  play     the Google Play service account file
  apple    the App Store Connect key (.p8) and its two ids
  sentry   the token that reads crash numbers (organization token, scope org:read)
  cloud    copies the settings file, ready to paste in Xcode Cloud as the secret PROD_CONFIG_B64
#>
param(
    [Parameter(Mandatory = $true)][string]$App,
    [ValidateSet('all', 'files', 'android', 'play', 'apple', 'sentry', 'cloud', 'check')][string]$Only = 'all'
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $App).Path
$about = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $root 'release\app.json') | ConvertFrom-Json
Push-Location -LiteralPath $root
try { $repo = gh repo view --json nameWithOwner --jq .nameWithOwner } finally { Pop-Location }
if (-not $repo) { throw 'GitHub does not know this folder' }
$code = if ($about.app_dir) { Join-Path $root $about.app_dir } else { $root }

function Set-Key([string]$name, [string]$value) {
    if ([string]::IsNullOrWhiteSpace($value)) { throw "$name is empty, nothing was saved" }
    # Written to gh's input, so the value never shows up in a command line.
    $start = New-Object System.Diagnostics.ProcessStartInfo 'gh', "secret set $name --repo $repo"
    $start.UseShellExecute = $false
    $start.RedirectStandardInput = $true
    $process = [System.Diagnostics.Process]::Start($start)
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($value)
    $process.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $process.StandardInput.Close()
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) { throw "GitHub refused $name" }
}

function Read-Hidden([string]$prompt) {
    $secure = Read-Host $prompt -AsSecureString
    (New-Object System.Net.NetworkCredential('', $secure)).Password.Trim()
}

function Read-Path([string]$prompt) {
    $path = (Read-Host "$prompt (Enter to skip)").Trim().Trim('"')
    if (-not $path) { return $null }
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "There is no file at $path" }
    $path
}

function Get-Base64([string]$path) { [Convert]::ToBase64String([IO.File]::ReadAllBytes($path)) }

function Save-Files {
    $all = [ordered]@{}
    foreach ($name in $about.private_files) {
        $path = Join-Path $root $name
        if (-not (Test-Path -LiteralPath $path)) { throw "$name was not found" }
        $all[$name] = Get-Base64 $path
    }
    $json = $all | ConvertTo-Json -Compress
    Set-Key 'APP_FILES_B64' ([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))
}

function Save-Android {
    $properties = Join-Path $code 'android\key.properties'
    $line = Get-Content -LiteralPath $properties | Where-Object { $_ -match '^\s*storeFile\s*=' } | Select-Object -First 1
    $store = ($line -split '=', 2)[1].Trim().Replace('\\', '\').Replace('\:', ':')
    if (-not [IO.Path]::IsPathRooted($store)) { $store = Join-Path $code "android\app\$store" }
    if (-not (Test-Path -LiteralPath $store)) { throw 'The signing key named in key.properties was not found' }
    Set-Key 'ANDROID_KEYSTORE_B64' (Get-Base64 $store)
    Set-Key 'ANDROID_KEY_PROPERTIES_B64' (Get-Base64 $properties)
}

function Save-Play {
    $path = Read-Path 'Google Play: path of the service account .json file'
    if (-not $path) { return $false }
    $text = [IO.File]::ReadAllText($path)
    Set-Key 'PLAY_SERVICE_ACCOUNT_JSON' $text
    # An address, not a secret: Play Console has to know it.
    Write-Host "Play Console > Users and permissions must list: $(($text | ConvertFrom-Json).client_email)" -ForegroundColor Yellow
}

function Save-Apple {
    $path = Read-Path 'App Store: path of the App Store Connect AuthKey .p8 file'
    if (-not $path) { return $false }
    $keyId = (Read-Host 'Key ID').Trim()
    $issuer = (Read-Host 'Issuer ID').Trim()
    Set-Key 'ASC_KEY_P8' ([IO.File]::ReadAllText($path))
    Set-Key 'ASC_KEY_ID' $keyId
    Set-Key 'ASC_ISSUER_ID' $issuer
}

function Save-Sentry {
    $token = Read-Hidden 'Sentry token, hidden (Enter to skip)'
    if (-not $token) { return $false }
    Set-Key 'SENTRY_AUTH_TOKEN' $token
}

if ($Only -eq 'cloud') {
    Set-Clipboard (Get-Base64 (Join-Path $code $about.config))
    Write-Host 'Copied. Paste it in Xcode Cloud as the secret PROD_CONFIG_B64, then copy something else.' -ForegroundColor Green
    exit 0
}
if ($Only -eq 'check') { gh secret list --repo $repo; exit 0 }
$todo = [ordered]@{
    files   = { if ($about.private_files) { Save-Files } else { $false } }
    android = { if ($about.android) { Save-Android } else { $false } }
    play    = { if ($about.android) { Save-Play } else { $false } }
    apple   = { if ($about.ios) { Save-Apple } else { $false } }
    sentry  = { if ($about.sentry) { Save-Sentry } else { $false } }
}
foreach ($name in $todo.Keys) {
    if ($Only -ne 'all' -and $Only -ne $name) { continue }
    if (@(& $todo[$name]) -contains $false) { Write-Host "$name skipped" -ForegroundColor DarkYellow }
    else { Write-Host "$name saved in $repo" -ForegroundColor Green }
}
