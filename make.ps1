# Windows twin of the Makefile. Usage: .\make.ps1 test | run | package | upload | deploy-app | venv | clean
param([ValidateSet("venv", "test", "run", "package", "upload", "deploy-app", "clean")][string]$Target = "test")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Py = ".venv\Scripts\python.exe"

function Initialize-Venv {
    if (-not (Test-Path $Py)) {
        py -3.11 -m venv .venv
        & $Py -m pip install -q -r requirements-dev.txt
    }
}

switch ($Target) {
    "venv"    { Initialize-Venv }
    "test"    { Initialize-Venv; & $Py -m pytest -q; exit $LASTEXITCODE }
    "run"     { Initialize-Venv; & $Py -m uvicorn service.app:app --port 8000 }
    "package" { Initialize-Venv; & $Py -m scripts.package; exit $LASTEXITCODE }
    # Needs $env:ARTIFACT_BUCKETS = "us-east-1=<bucket A>,us-west-2=<bucket B>" and $env:AWS_PROFILE = "durable"
    "upload"  { Initialize-Venv; & $Py -m scripts.upload; exit $LASTEXITCODE }
    "deploy-app" { Initialize-Venv; & $Py -m scripts.deploy_app; exit $LASTEXITCODE }
    "clean"   { Remove-Item -Recurse -Force build, .venv, .pytest_cache -ErrorAction SilentlyContinue }
}
