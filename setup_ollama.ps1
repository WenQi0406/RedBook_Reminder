[CmdletBinding()]
param(
    [string]$Model = 'gemma3:4b',
    [switch]$PullModel,
    [switch]$StartService
)

$ErrorActionPreference = 'Stop'
$baseUrl = 'http://127.0.0.1:11434'

function Find-Ollama {
    $command = Get-Command ollama -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }

    $knownPaths = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
        (Join-Path $env:ProgramFiles 'Ollama\ollama.exe')
    )
    foreach ($path in $knownPaths) {
        if ($path -and (Test-Path -LiteralPath $path)) {
            return $path
        }
    }
    return $null
}

function Test-OllamaService {
    try {
        $null = Invoke-RestMethod -Uri ($baseUrl + '/api/tags') -Method Get -TimeoutSec 3
        return $true
    } catch {
        return $false
    }
}

$ollama = Find-Ollama
if (-not $ollama) {
    Write-Host 'Ollama was not found. Running the official Windows installer...'
    Invoke-Expression ((Invoke-WebRequest -UseBasicParsing 'https://ollama.com/install.ps1').Content)
    $ollama = Find-Ollama
}

if (-not $ollama) {
    throw 'Ollama installation completed without an ollama.exe in the expected location.'
}

Write-Host ("Ollama executable: {0}" -f $ollama)
& $ollama --version

if ($StartService -and -not (Test-OllamaService)) {
    Write-Host 'Starting the local Ollama service...'
    Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden
    $ready = $false
    1..20 | ForEach-Object {
        if (-not $ready) {
            Start-Sleep -Seconds 1
            $ready = Test-OllamaService
        }
    }
    if (-not $ready) {
        Write-Warning 'Ollama is installed, but the local service did not answer within 20 seconds. Start Ollama from the Start menu and retry.'
    }
}

if ($PullModel) {
    if (-not (Test-OllamaService)) {
        throw 'The Ollama service is not reachable. Start Ollama, then run setup_ollama.ps1 -PullModel again.'
    }
    Write-Host ("Pulling model {0}..." -f $Model)
    & $ollama pull $Model
    if ($LASTEXITCODE -ne 0) {
        throw ("Unable to pull Ollama model {0}." -f $Model)
    }
}
