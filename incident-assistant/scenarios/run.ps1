# Runs one timed incident scenario in the LOCAL kind cluster (Days 14 and 15).
#   powershell -ExecutionPolicy Bypass -File .\scenarios\run.ps1 -Scenario 1                  # assisted, rules
#   powershell -ExecutionPolicy Bypass -File .\scenarios\run.ps1 -Scenario 1 -Model bedrock   # assisted, Bedrock
#   powershell -ExecutionPolicy Bypass -File .\scenarios\run.ps1 -Scenario 1 -Mode manual     # you investigate alone
# Both modes start the clock when the incident is READY (after the fault and the wait), never before.
# Every run is saved in its own folder: reports\runs\<run-id>\. It refuses to run anywhere but kind.
param(
    [Parameter(Mandatory = $true)][ValidateSet("1", "2", "3", "4", "5")][string]$Scenario,
    [ValidateSet("assisted", "manual")][string]$Mode = "assisted",
    [ValidateSet("rules", "bedrock")][string]$Model = "rules",
    [int]$WaitSeconds = 120
)
$python = ".\.venv\Scripts\python.exe"
$ctx = kubectl config current-context
if ($ctx -ne "kind-sre-lab") { Write-Host "Refusing: the current context is '$ctx', not kind-sre-lab." -ForegroundColor Red; exit 1 }
if ($Mode -eq "assisted") {
    if (-not $env:ASSISTANT_KUBECONFIG -or -not (Test-Path $env:ASSISTANT_KUBECONFIG)) {
        Write-Host "Set ASSISTANT_KUBECONFIG to the assistant's read-only login file first (Day 10)." -ForegroundColor Red; exit 1
    }
    if (-not $env:ASSISTANT_PROM_URL) { Write-Host "Note: ASSISTANT_PROM_URL is not set, so metrics will be estimated from logs." -ForegroundColor Yellow }
}

$info = (Get-Content evaluation\scenarios.json -Raw | ConvertFrom-Json).$Scenario
if ($Mode -eq "manual") { Write-Host "Scenario $Scenario (manual run: the title stays hidden)" -ForegroundColor Cyan }
else { Write-Host "Scenario $Scenario - $($info.title)" -ForegroundColor Cyan }
$answer = Read-Host "Break the kind cluster for this scenario now? (y/n)"
if ($answer -ne "y") { exit 0 }

# 1. Setup: create the run (its own folder), inject the fault, wait. None of this is timed.
$run = & $python -m evaluation.runs start --scenario $Scenario --mode $Mode --model $Model
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host "Run id: $run"
switch ($Scenario) {
    "1" { helm upgrade shop ..\helm\shop -n shop --reuse-values --set-string api.failureRate=0.3 }
    "2" { helm upgrade shop ..\helm\shop -n shop --reuse-values --set-string worker.pollIntervalSeconds=abc }
    "3" { helm upgrade shop ..\helm\shop -n shop --reuse-values --set-string image.tag=does-not-exist }
    "4" { helm upgrade shop ..\helm\shop -n shop --reuse-values --set-string api.resources.limits.memory=20Mi --set-string api.resources.requests.memory=16Mi }
    "5" { kubectl scale deployment postgres -n shop --replicas=0 }
}
if ($LASTEXITCODE -ne 0) {
    & $python -m evaluation.runs abort --run $run
    Write-Host "The change failed. The run is marked aborted and will not be scored." -ForegroundColor Red; exit 1
}
Write-Host "Waiting $WaitSeconds seconds for the symptoms to show..."
Start-Sleep -Seconds $WaitSeconds

# 2. The incident is ready: the clock starts here, in BOTH modes.
& $python -m evaluation.runs ready --run $run

if ($Mode -eq "assisted") {
    $env:ASSISTANT_LIVE = "1"
    $env:ASSISTANT_SELECTOR = $info.selector
    $report = & $python -m evaluation.runs assist --run $run | Select-Object -Last 1
    if ($LASTEXITCODE -ne 0) { exit 1 }
    if (Get-Command code -ErrorAction SilentlyContinue) { code $report } else { notepad $report }
    & $python -m evaluation.runs review --run $run      # asks you to press Enter when you have decided
}
else {
    & $python -m evaluation.runs manual --run $run      # records your diagnosis, THEN shows the answer key
}
Write-Host "Saved in reports\runs\$run and listed in evaluation\runs.csv" -ForegroundColor Green

# 3. Undo (not timed).
$undo = Read-Host "Undo the scenario now? (y/n)"
if ($undo -eq "y") {
    if ($Scenario -eq "5") { kubectl scale deployment postgres -n shop --replicas=1 }
    # Undo = reinstall the known-good settings (chart defaults + kind values). Not "helm rollback":
    # a rollback can land on an earlier broken revision, and --reuse-values carries old faults forward.
    else { helm upgrade shop ..\helm\shop -n shop -f ..\helm\shop\values-kind.yaml }
}