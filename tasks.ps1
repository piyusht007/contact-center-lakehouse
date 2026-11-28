<#
.SYNOPSIS
  Windows equivalent of the Makefile.  Usage: .\tasks.ps1 <target>
  Targets: install, lint, format, test, generate, run, validate, kpis, export, all, incremental, append, compare-full, spark, clean
#>
param([Parameter(Position = 0)][string]$Target = "help", [string]$Data = "data")

$ErrorActionPreference = "Stop"
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

function Invoke-Py { & $Py @args; if ($LASTEXITCODE) { exit $LASTEXITCODE } }

switch ($Target) {
    "install" {
        python -m venv (Join-Path $PSScriptRoot ".venv")
        Invoke-Py -m pip install --upgrade pip
        Invoke-Py -m pip install -e ".[dev]"
    }
    "lint"     { Invoke-Py -m ruff check .; Invoke-Py -m ruff format --check . }
    "format"   { Invoke-Py -m ruff format .; Invoke-Py -m ruff check . --fix }
    "test"     { Invoke-Py -m pytest }
    "generate" { Invoke-Py -m cclakehouse --data $Data generate }
    "run"      { Invoke-Py -m cclakehouse --data $Data run --engine local }
    "validate" { Invoke-Py -m cclakehouse --data $Data validate }
    "kpis"     { Invoke-Py -m cclakehouse --data $Data kpis }
    "export"   { Invoke-Py -m cclakehouse --data $Data export }
    "all"      { Invoke-Py -m cclakehouse --data $Data all }
    "incremental"  { Invoke-Py -m cclakehouse --data $Data run --mode incremental }
    "append"       { Invoke-Py -m cclakehouse --data $Data generate --append --days 2 }
    "compare-full" { Invoke-Py -m cclakehouse --data $Data validate --compare-full }
    "spark"    { Invoke-Py -m cclakehouse --data $Data run --engine spark }
    "clean" {
        foreach ($p in @($Data, ".pytest_cache", ".pytest-tmp", ".ruff_cache", "spark-warehouse")) {
            if (Test-Path $p) { Remove-Item -Recurse -Force $p }
        }
        Get-ChildItem -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
    }
    default { Get-Help $PSCommandPath }
}
