$ErrorActionPreference = 'Stop'
$target = Join-Path $PSScriptRoot '.env'
if (Test-Path -LiteralPath $target) {
    Write-Output '.env already exists. Edit it to configure the bot.'
    exit 0
}

$random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $bytes = New-Object byte[] 24
    $random.GetBytes($bytes)
    $password = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
} finally {
    $random.Dispose()
}

$template = [IO.File]::ReadAllText((Join-Path $PSScriptRoot '.env.example'))
$content = $template -replace '(?m)^POSTGRES_PASSWORD=(?=\r?$)', "POSTGRES_PASSWORD=$password"
$file = [IO.File]::Open($target, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
try {
    $payload = [Text.UTF8Encoding]::new($false).GetBytes($content)
    $file.Write($payload, 0, $payload.Length)
} finally {
    $file.Dispose()
}
Write-Output 'Created .env. Set your Telegram token, admin ID, target chat and AI key.'
