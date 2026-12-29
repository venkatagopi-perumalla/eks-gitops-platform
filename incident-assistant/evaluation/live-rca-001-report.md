# Incident report: ManualInvestigation

| | |
|---|---|
| Case | `live` |
| Alert started | 2026-12-26T16:46:32Z |
| Peak error ratio | 0.302 |
| Reasoning | offline rules (no AI model) |
| Diagnosis | `config_change` |
| Confidence | **high** |
| Secrets removed before reasoning | 0 |

## Likely cause
Deployment revision 2 ("deployment/api rolled out api-5fb7fdd747 (was api-9548755db)") added `FAILURE_RATE: "0.3"` in deployment/api. It rolled out just before the errors started.

## Claims and the evidence behind them
- Deployment revision 2 added `FAILURE_RATE: "0.3"`. [D1]
- The change rolled out as ReplicaSet api-5fb7fdd747, before the first 5xx. [E32, E45, M2]
- Requests failed with 5xx after the rollout. [L1, L10, L14, L16, L20, L22, L23, L27, L29, L36, L43, L46, L50, M1, M2]
- Health checks kept passing, so Kubernetes did not stop the rollout. [L3, L7, L19, L26, L30, L41, L49]

## Evidence cited
- `M1` error_ratio_peak: 0.302
- `M2` first_5xx_seen: 2026-12-26T16:33:33Z
- `E32` 2026-12-26T16:31:56Z deployment/api ScalingReplicaSet: Scaled up replica set api-5fb7fdd747 from 0 to 1
- `E45` 2026-12-26T16:32:03Z deployment/api ScalingReplicaSet: Scaled up replica set api-5fb7fdd747 from 1 to 2
- `L1` 2026-12-26T16:42:55Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L3` 2026-12-26T16:42:56Z api-5fb7fdd747-2n6kw "GET /health HTTP/1.1" 200
- `L7` 2026-12-26T16:42:58Z api-5fb7fdd747-2n6kw "GET /ready HTTP/1.1" 200
- `L10` 2026-12-26T16:42:58Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L14` 2026-12-26T16:43:01Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L16` 2026-12-26T16:43:02Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L19` 2026-12-26T16:43:03Z api-5fb7fdd747-2n6kw "GET /ready HTTP/1.1" 200
- `L20` 2026-12-26T16:43:03Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L22` 2026-12-26T16:43:04Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L23` 2026-12-26T16:43:05Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L26` 2026-12-26T16:43:06Z api-5fb7fdd747-2n6kw "GET /health HTTP/1.1" 200
- `L27` 2026-12-26T16:43:06Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L29` 2026-12-26T16:43:07Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L30` 2026-12-26T16:43:08Z api-5fb7fdd747-2n6kw "GET /ready HTTP/1.1" 200
- `L36` 2026-12-26T16:43:10Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L41` 2026-12-26T16:43:13Z api-5fb7fdd747-2n6kw "GET /ready HTTP/1.1" 200
- `L43` 2026-12-26T16:43:13Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L46` 2026-12-26T16:43:15Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `L49` 2026-12-26T16:43:16Z api-5fb7fdd747-2n6kw "GET /health HTTP/1.1" 200
- `L50` 2026-12-26T16:43:16Z api-5fb7fdd747-2n6kw "GET /orders HTTP/1.1" 500
- `D1` commit 2 added FAILURE_RATE: "0.3" in deployment/api

## Other observations
- Alert ManualInvestigation fired at 2026-12-26T16:46:32Z, peak error ratio 0.302.
- First 5xx seen at 2026-12-26T16:33:33Z; new ReplicaSet api-5fb7fdd747 rolled out at 2026-12-26T16:32:03Z.
- /orders failed 134 of 419 sampled requests, on 1 different pods.
- /health and /ready kept passing; latency: max 1.000s in the last 30 minutes; restarts: 2 restarts in the last 30 minutes.

## What is still uncertain
- None

## What to check next
- Confirm the error ratio returns to 0 after the revert.

## Recommendation (for a human to approve)
Revert the change through Git (undo the commit that set `FAILURE_RATE: "0.3"`) so the next deploy rolls it back. A human approves the merge.

## Checks on this answer
- Passed: every name appears in the evidence, and the cited evidence supports the diagnosis.

*The assistant has read-only access and has not changed anything.*
