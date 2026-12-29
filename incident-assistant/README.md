# AI SRE Incident Assistant

An incident assistant for Kubernetes that investigates an alert, gathers evidence through a
**read-only** MCP server, works out the likely cause, checks its own claims against the evidence,
and writes a report for a human to act on. It never changes the cluster.

It runs offline with a rules model (free, no API key) or with Claude on Amazon Bedrock, and it can
be started automatically by Alertmanager.

## What it does

When an alert fires (or you start it by hand), the assistant:

1. **Collects evidence** through an MCP server with read-only tools: the alert, Prometheus metrics,
   Kubernetes events, application logs, pod status, logs from before a restart, and what changed
   in the last rollout.
2. **Finds signals** in that evidence (which routes fail, when the first 5xx appeared, which
   ReplicaSet rolled out, which setting changed).
3. **Removes secrets** before any reasoning (passwords, tokens and keys in logs, settings and URLs).
4. **Reasons** about the cause with the rules model or with Claude on Bedrock.
5. **Checks every claim**: each claim must cite evidence IDs, the cited evidence must support the
   diagnosis, names must appear in the evidence, and the timing must fit (a change cannot cause
   errors that started before it).
6. **Writes a report**: likely cause, claims with their evidence, what is still uncertain, what to
   check next, and a recommendation for a human to approve through Git.

```mermaid
flowchart LR
    P[Prometheus SLO alert] --> AM[Alertmanager]
    AM -->|webhook| W[assistant.webhook]
    W --> G
    subgraph G[LangGraph workflow]
        L[load evidence] --> S[find signals] --> R[redact + reason] --> C[check claims] --> RP[write report]
    end
    L <-->|MCP, read-only tools| M[assistant.mcp_server]
    M -->|own read-only ServiceAccount| K[(Kubernetes API)]
    M -->|query_range only| PR[(Prometheus)]
    RP --> OUT[Markdown report + JSON]
```

Diagnosis types: `config_change`, `bad_rollout`, `crash_loop`, `image_pull`, `oom`,
`dependency_down`, `unknown`.

## Safety by design

- **Two locks on Kubernetes access.** The assistant uses its own login file, built from a short-lived
  token for a read-only ServiceAccount (`k8s/readonly-rbac.yaml`), never the admin login. The code
  also allows only the kubectl verbs `get` and `logs`. Checked with `kubectl auth can-i`: reading
  pods works; deleting pods and reading Secrets is forbidden.
- **Minimal environment for the MCP server.** It receives only `ASSISTANT_*` settings: no AWS keys
  and no admin `KUBECONFIG`.
- **Prometheus queries only** (`/api/v1/query_range`); any other path is refused.
- **Secrets are redacted before reasoning**, including quoted values and secrets inside JSON keys.
- **An unreadable model answer becomes a safe `unknown` report** instead of a crash.
- **The webhook requires a long bearer token**, investigates each alert once, and leaves a note if an
  investigation fails.
- **Recommendations go through Git for a human to approve.** The assistant never runs a fix.

## Results

All results come from a local kind cluster (`sre-lab`) running a small shop app (api, worker,
frontend, postgres) with a light kube-prometheus-stack. Full tables:
[`evaluation/results.md`](evaluation/results-day14.md).

### Five live incident scenarios (rules model)

| # | Scenario | Assistant result |
|---|---|---|
| 1 | API returns 500s (`api.failureRate=0.3`) | `config_change`, high: names `FAILURE_RATE: "0.3"` |
| 2 | Worker crash loop (`pollIntervalSeconds=abc`) | `crash_loop`, high: cites the `ValueError ... 'abc'` traceback |
| 3 | Bad image tag | `image_pull`, high: names the `does-not-exist` images |
| 4 | API out of memory (20Mi limit) | `oom`, high: `OOMKilled`, exit code 137 |
| 5 | Database scaled to 0 | `dependency_down`: names postgres, cites the scale-down event |

- Final runs: **5 of 5 correct**, every report passing its own checks.
- Time to decision with the assistant (from "incident ready" to "human agrees"): **about 1.3 to 2.2
  minutes** for scenarios 1 to 4, and about 6 minutes for scenario 5 (a long report to read).
- Every run is kept, including the early failures (9 runs, 7 correct).

### Manual comparison

The same five scenarios were investigated by hand: **3 of 5 correct**. The two misses (scenarios 1
and 5) were exactly the cases where the assistant's evidence makes the cause explicit (the rollout
diff and the postgres scale-down event).

No speed-up figure is claimed. The manual times are not a fair comparison: the person had already
seen the scenarios, some runs started before the clock or stopped early, and some had hints.

### Started by Alertmanager

The SLO alert `ShopApiErrorBudgetFastBurn` fired in Prometheus, Alertmanager sent it to the webhook,
and the assistant produced a `config_change`, high-confidence report naming `FAILURE_RATE: "0.3"`,
with no human starting the investigation. Sample:
[`evaluation/alertmanager-triggered-report.md`](evaluation/alertmanager-triggered-report.md).
In the kind lab the alert threshold is lowered to 2% so it fires within minutes; the real SLO uses 7.2%.

### On Amazon EKS

Scenario 1 was also run on Amazon EKS (`eu-north-1`, 2 Spot nodes, created with this repo's Terraform and
destroyed the same day). The assistant used its own read-only login and EKS's Prometheus, and reported
`config_change`, high confidence, naming `FAILURE_RATE: "0.3"`, with every check passing:
[`evaluation/eks-scenario-1-report.md`](evaluation/eks-scenario-1-report.md). The run cost about $1.30.

### Claude on Amazon Bedrock

Bedrock (Claude Haiku 4.5, `eu-north-1`, EU inference profile) is optional. On the replayed RCA-001
cases it gave a high-confidence `config_change` with the Git diff and a medium-confidence
`bad_rollout` without it. Notes, prices and the issues found on the way:
[`evaluation/bedrock-notes.md`](evaluation/bedrock-notes.md).

## Found only on a live cluster

Testing on a real cluster exposed problems the offline tests could not, each fixed with a test:

1. Newer Kubernetes writes "Scaled down replica set X **from 1 to 0**"; the rule only knew the older wording.
2. A database at 0 is now checked before any rollout diff, so an older, unrelated diff cannot win.
3. Traffic runs inside the cluster, because a port-forward dies on every rollout.
4. A crash loop is detected from restarts and the last exit, not only from the back-off state.
5. A pod that has recovered is not treated as the incident.
6. kubectl's "unable to retrieve container logs" message is skipped; the current container's logs are used.
7. Pods that never started no longer crash log collection; a failing MCP tool says which one failed.
8. The incident start is the start of the latest run of errors, so an earlier blip is ignored.
9. Errors that have already stopped (for example after a rollback) are not blamed on the rollback.
10. A healthy cluster gives "no incident" instead of a guessed cause.

## Run it

Requirements: Python 3.12+, and for live mode a kind cluster, kubectl and Helm.

```powershell
cd incident-assistant
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest -q                      # offline tests, no cluster needed
.\demo.ps1                               # replays RCA-001 through MCP and writes two reports
```

Live investigation (kind, read-only):

```powershell
$env:ASSISTANT_LIVE = "1"
$env:ASSISTANT_KUBECONFIG = (Resolve-Path assistant-kubeconfig.yaml).Path   # the read-only login file
$env:ASSISTANT_PROM_URL = "http://localhost:9090"                           # Prometheus port-forward
python -m assistant.cli --case live --source mcp
```

Timed scenario runs and scoring:

```powershell
powershell -ExecutionPolicy Bypass -File .\scenarios\run.ps1 -Scenario 1                 # assisted
powershell -ExecutionPolicy Bypass -File .\scenarios\run.ps1 -Scenario 1 -Mode manual    # by hand
python -m evaluation.score --runs evaluation/runs.csv
```

Alertmanager webhook:

```powershell
$env:ASSISTANT_WEBHOOK_TOKEN = "<long random string>"   # never commit it
python -m assistant.webhook --port 8085
```

The read-only login file and the local Alertmanager config hold tokens; both are ignored by Git.

## Continuous integration

Every pull request that touches the assistant runs the offline tests on Linux, replays both RCA-001
cases through MCP, scores them against the answer key with `--strict`, uploads the reports, and runs
the PowerShell demo on Windows. No secrets or cloud access are used.

## Project layout

```
assistant/       workflow (graph.py), evidence, signals, models, checks, redaction, report,
                 MCP server and client, live collectors, Prometheus queries, webhook, command line
tests/           offline tests (fixtures, fake model, fake kubectl and fake Prometheus)
fixtures/        RCA-001 evidence bundles (with and without the Git diff)
evaluation/      answer key, scenarios, scoring, run recorder, results
scenarios/       run.ps1: inject a fault in kind, time the investigation, undo
k8s/             read-only RBAC and light monitoring values for kind
```

## Limits

- The rules model covers the seven diagnosis types above; anything else is `unknown`.
- The scorer's keyword check can pass a report whose cause names the wrong pod; human review caught
  the one case where this happened.
- Results come from a single-node kind cluster, not production. Loki was skipped on an 8 GB laptop;
  logs come from `kubectl logs`.
- The manual comparison is not a controlled study (see above).