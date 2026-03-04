param(
    [string]$Host = "127.0.0.1",
    [int]$Port = 8090,
    [switch]$NoReload
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoDir = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$ParentDir = (Resolve-Path (Join-Path $RepoDir "..")).Path
$PackageName = Split-Path $RepoDir -Leaf
$VenvDir = Join-Path $RepoDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonBootstrapExe = "py"
    $PythonBootstrapPrefix = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonBootstrapExe = "python"
    $PythonBootstrapPrefix = @()
} else {
    throw "Python 3 is required but was not found on PATH."
}

Set-Location $ParentDir

if (-not (Test-Path $VenvPython)) {
    & $PythonBootstrapExe @PythonBootstrapPrefix -m venv $VenvDir
}

& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $RepoDir "requirements.txt")

$AppTarget = "$PackageName.app:app"
$UvicornArgs = @("-m", "uvicorn", $AppTarget, "--host", $Host, "--port", $Port.ToString())
if (-not $NoReload) {
    $UvicornArgs += "--reload"
    $UvicornArgs += @("--reload-dir", $RepoDir)
}

Write-Host "Starting API at http://$Host`:$Port/"
& $VenvPython @UvicornArgs
