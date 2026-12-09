param([string]$PythonExecutable)
$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $projectDirectory
$env:PYTHONPATH = Join-Path $projectDirectory 'src'
if (-not $PythonExecutable) {
    $PythonExecutable = Join-Path $projectDirectory '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $PythonExecutable)) {
        $existingEnvironment = Join-Path $projectDirectory '../../NLP-Team-Project/.venv/Scripts/python.exe'
        if (Test-Path -LiteralPath $existingEnvironment) {
            $PythonExecutable = (Resolve-Path -LiteralPath $existingEnvironment).Path
        }
    }
}
if (-not (Test-Path -LiteralPath $pythonExecutable)) {
    throw '请先按 requirements-c.lock 安装项目 Python 3.12 环境。'
}
Write-Host '助手地址 http://127.0.0.1:8765'
Write-Host '保持此窗口运行，按 Ctrl+C 停止服务。'
& $pythonExecutable -m scholar_c.app --port 8765
