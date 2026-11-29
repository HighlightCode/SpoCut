$ErrorActionPreference = 'Stop'
$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$ollamaExe = Join-Path $workspaceRoot 'tools\ollama\ollama.exe'
$modelsPath = Join-Path $workspaceRoot 'tools\ollama-models'
if (-not (Test-Path -LiteralPath $ollamaExe)) { throw 'Ollama executable not found under tools\ollama.' }
try {
    Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 | Out-Null
    Write-Output 'Ollama is already responding on 127.0.0.1:11434.'
    return
} catch { }
$env:OLLAMA_MODELS = $modelsPath
$env:OLLAMA_HOST = '127.0.0.1:11434'
Start-Process -FilePath $ollamaExe -ArgumentList 'serve' -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $workspaceRoot 'tools\ollama-server.log') `
    -RedirectStandardError (Join-Path $workspaceRoot 'tools\ollama-server-error.log')
Write-Output "Ollama started; models: $modelsPath"
