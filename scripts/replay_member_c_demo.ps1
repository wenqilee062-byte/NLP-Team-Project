$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $python = (Resolve-Path '.venv/Scripts/python.exe').Path
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $run = "runs/demo-$stamp"
    $source = "$run/enriched-$stamp"
    function Run-Python {
        & $python @args
        if ($LASTEXITCODE -ne 0) { throw "Python exited with code $LASTEXITCODE" }
    }
    $env:PYTHONPATH = 'src'
    Run-Python -m scholar_a run --config configs/chen_lu.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache --output "$run/discovery"
    Run-Python -m scholar_a refine --source "$run/discovery" --config configs/chen_lu.toml --chronology configs/chronology_reviews.json --offline --cache-dir data/http-cache-round2 --output $source
    Run-Python -m scholar_a handoff --source $source --output "$run/handoff"
    Run-Python -m scholar_b run --handoff "$run/handoff" --mode full --offline --cache-dir .cache/fulltext --output "$run/reading"
    Run-Python scripts/member_c_dashboard.py "$run/reading" "$run/report" --source $source --handoff "$run/handoff"
    Write-Host (Resolve-Path "$run/report/index.html").Path
} finally {
    Pop-Location
}
