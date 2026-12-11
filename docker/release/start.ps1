$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Invoke-Docker {
    & docker @args
    if ($LASTEXITCODE -ne 0) {
        throw "Docker command failed (exit $LASTEXITCODE). See the output above."
    }
}

function Read-SetupSecret([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $buffer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        [Runtime.InteropServices.Marshal]::PtrToStringBSTR($buffer)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($buffer)
        $secure.Dispose()
    }
}

function Set-OptionalValue([hashtable]$Setup, [string]$Key, [string]$Value) {
    if ($Value -match "['\\\r\n]") {
        throw "Use .env directly for $Key values containing an apostrophe, backslash, or newline."
    }
    if ($Value) { $Setup[$Key] = "'$Value'" }
}

try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Install and start Docker Desktop with Linux containers.'
    }
    Invoke-Docker compose version | Out-Null
    if ((Invoke-Docker info --format '{{.OSType}}') -ne 'linux') {
        throw 'Start Docker Desktop in Linux container mode and try again.'
    }

    $compose = @('compose', '--env-file', '.env', '-f', 'compose.yaml')
    $created = $false
    if (-not (Test-Path -LiteralPath '.env')) {
        $setup = @{}
        $wsPattern = '^wss?://[^\s/?#@]+(/[^\s?#]*)?$'
        $wsUrl = $env:MESSAGE_WS_URL
        $wsToken = $env:MESSAGE_WS_ACCESS_TOKEN
        if (-not [Console]::IsInputRedirected -and $env:WHALECHAN_NONINTERACTIVE -ne '1') {
            while ($wsUrl -cnotmatch $wsPattern) {
                $wsUrl = Read-Host 'OneBot forward WebSocket URL (NapCat or SnowLuma, e.g. ws://host.docker.internal:3001)'
                if ($null -eq $wsUrl) { throw 'OneBot WebSocket URL is required.' }
                if ($wsUrl -cnotmatch $wsPattern) {
                    Write-Host 'Enter a ws:// or wss:// URL with a host, without credentials or a query string.'
                }
            }
            if (-not $wsToken) { $wsToken = Read-SetupSecret 'OneBot WebSocket access token (Enter if unset)' }
            if ((Read-Host 'Configure optional settings now? [y/N]') -eq 'y') {
                $owner = Read-Host 'Owner QQ (Enter to skip)'
                if ($owner -and $owner -notmatch '^[1-9][0-9]{0,14}$') {
                    throw 'Owner QQ must be a positive number with up to 15 digits.'
                }
                Set-OptionalValue $setup QQBOT_OWNER_QQ $owner
                $port = Read-Host 'Web port (Enter to keep the default)'
                if ($port -and ($port -notmatch '^[1-9][0-9]{0,4}$' -or [int]$port -gt 65535)) {
                    throw 'Web port must be between 1 and 65535.'
                }
                Set-OptionalValue $setup WHALECHAN_PORT $port

                $apiToken = Read-SetupSecret 'AI API token (Enter to skip)'
                if ($apiToken) {
                    $provider = Read-Host 'AI protocol [1=OpenAI-compatible, 2=Gemini, Enter=1]'
                    $defaultUrl = ''
                    switch ($provider) {
                        { $_ -in '', '1' } { $provider = 'openai' }
                        '2' {
                            $provider = 'google_genai'
                            $defaultUrl = 'https://legendary-twilight-b5a896.netlify.app'
                        }
                        default { throw 'Select AI protocol 1 or 2.' }
                    }
                    $model = Read-Host 'AI model name (Enter to configure later)'
                    $urlLabel = if ($defaultUrl) { $defaultUrl } else { 'provider default' }
                    $apiUrl = Read-Host "AI base URL (Enter for $urlLabel)"
                    if ($apiUrl -and $apiUrl -notmatch '^https?://[^\s/?#@]+(/[^\s?#]*)?$') {
                        throw 'Use an HTTP(S) base URL without credentials or query parameters.'
                    }
                    if (-not $apiUrl) { $apiUrl = $defaultUrl }
                    Set-OptionalValue $setup OPENAI_API_KEY $apiToken
                    Set-OptionalValue $setup QQBOT_AI_PROVIDER $provider
                    Set-OptionalValue $setup OPENAI_MODEL $model
                    Set-OptionalValue $setup OPENAI_BASE_URL $apiUrl
                }
            }
        }
        if ($wsUrl -cnotmatch $wsPattern) {
            throw 'Set MESSAGE_WS_URL to a valid OneBot ws:// or wss:// address before unattended first deployment.'
        }
        Set-OptionalValue $setup MESSAGE_WS_URL $wsUrl
        Set-OptionalValue $setup MESSAGE_WS_ACCESS_TOKEN $wsToken
        $setup.QQBOT_ENABLED = 'true'
        $setup.MESSAGE_WS_ENABLED = 'true'

        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        function New-HexSecret {
            $bytes = New-Object byte[] 32
            $rng.GetBytes($bytes)
            [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
        }
        try {
            $signingKey = New-HexSecret
            $adminPassword = 'Whale-' + (New-HexSecret)
            $redisPassword = New-HexSecret
        } finally {
            $rng.Dispose()
        }
        $setup.SECRET_KEY = $signingKey
        $setup.INITIAL_ADMIN_PASSWORD = $adminPassword
        $setup.REDIS_PASSWORD = $redisPassword
        $content = [IO.File]::ReadAllText((Join-Path $PSScriptRoot '.env.example'))
        $content = [regex]::Replace($content, '(?m)^([A-Z_][A-Z_0-9]*)=[^\r\n]*', {
            param($match)
            $key = $match.Groups[1].Value
            if ($setup.ContainsKey($key)) { return "$key=$($setup[$key])" }
            return $match.Value
        })
        $pending = Join-Path $PSScriptRoot ('.env.tmp.' + [Guid]::NewGuid().ToString('N'))
        $target = Join-Path $PSScriptRoot '.env'
        try {
            [IO.File]::WriteAllText($pending, $content, [Text.UTF8Encoding]::new($false))
            try {
                [IO.File]::Move($pending, $target)
                $created = $true
            } catch [IO.IOException] {
                if (-not (Test-Path -LiteralPath $target -PathType Leaf)) { throw }
            }
        } finally {
            if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending }
        }
    }

    $images = @(Invoke-Docker @compose config --images)
    if ($images -contains 'whalechan-backend:local' -and $images -contains 'whalechan-web:local') {
        foreach ($image in @('whalechan-backend:local', 'whalechan-web:local')) {
            & docker image inspect --format '{{.Id}}' $image 2>$null | Out-Null
            if ($LASTEXITCODE -ne 0) {
                if (-not (Test-Path 'compose.build.yaml') -or -not (Test-Path '../../backend/pyproject.toml')) {
                    throw 'Local images are missing. Set the released image references in .env or use the source repository.'
                }
                Write-Host 'Building WhaleChan images from this source checkout...'
                Invoke-Docker @compose -f compose.build.yaml build
                break
            }
        }
    }

    Write-Host 'Checking required images...'
    Invoke-Docker @compose pull --policy missing
    Write-Host 'Starting WhaleChan...'
    try {
        Invoke-Docker @compose up -d --no-build --wait --wait-timeout 180
    } catch {
        & docker @compose ps
        Write-Host 'If the port is occupied, change WHALECHAN_PORT in .env.'
        Write-Host 'For container logs, run: docker compose logs --tail 80'
        throw
    }

    $address = Invoke-Docker @compose port web 80
    Write-Host "WhaleChan is ready at http://$address"
    Write-Host 'Username: admin'
    if ($created) {
        Write-Host "Initial password: $adminPassword"
    } else {
        Write-Host 'Use your current administrator password. The first-run value is in .env.'
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
