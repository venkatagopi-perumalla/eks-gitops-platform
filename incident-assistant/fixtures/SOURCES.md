# Where the RCA-001 evidence comes from

All times are UTC. London was UTC+1 on 12 October 2026.

| File | Exact or representative | Source |
|---|---|---|
| change.diff | exact | `git show 90d63c5`, author line removed |
| alert.json | exact name, time and value | Alertmanager, ShopApiErrorBudgetFastBurn |
| metrics.json | exact peak and first 5xx; latency and restarts summarised | Grafana Shop API dashboard |
| events.json | exact ReplicaSet names and times | `kubectl get events`, Argo CD history |
| logs.txt | representative sample of the real pattern | Loki, 500 responses on /orders |
