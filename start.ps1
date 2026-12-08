param(
    [string]$DataDir = (Join-Path $PSScriptRoot '../../O1_爆品早知道_资料包'),
    [string]$ModelPython = '',
    [int]$Port = 8765
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$serverArgs = @('server.py', '--data-dir', $DataDir, '--port', $Port)
if ($ModelPython) { $serverArgs += @('--model-python', $ModelPython) }
python @serverArgs
