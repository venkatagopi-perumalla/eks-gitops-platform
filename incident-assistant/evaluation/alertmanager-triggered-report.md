# Incident report: ShopApiErrorBudgetFastBurn

| | |
|---|---|
| Case | `live` |
| Alert started | 2026-12-29T12:34:23.235Z |
| Peak error ratio | 0.197 |
| Reasoning | offline rules (no AI model) |
| Diagnosis | `config_change` |
| Confidence | **high** |
| Secrets removed before reasoning | 0 |

## Likely cause
Deployment revision 21 ("deployment/api rolled out api-5fb7fdd747 (was api-9548755db)") added `FAILURE_RATE: "0.3"` in deployment/api. It rolled out just before the errors started.

## Claims and the evidence behind them
- Deployment revision 21 added `FAILURE_RATE: "0.3"`. [D1]
- The change rolled out as ReplicaSet api-5fb7fdd747, before the first 5xx. [E9, E21, E33, E43, M3]
- Requests failed with 5xx after the rollout. [L7, L8, L9, L21, L29, L33, L36, L50, M1, M3]
- Health checks kept passing, so Kubernetes did not stop the rollout. [L2, L4, L6, L11, L15, L18, L25, L28, L30, L37, L44, L46]

## Evidence cited
- `M1` error_ratio_peak: 0.197
- `M3` first_5xx_seen: 2026-12-29T12:31:27Z
- `E9` 2026-12-29T12:20:59Z deployment/api ScalingReplicaSet: Scaled up replica set api-9548755db from 0 to 1
- `E21` 2026-12-29T12:21:12Z deployment/api ScalingReplicaSet: Scaled up replica set api-9548755db from 1 to 2
- `E33` 2026-12-29T12:30:27Z deployment/api ScalingReplicaSet: Scaled up replica set api-5fb7fdd747 from 0 to 1
- `E43` 2026-12-29T12:30:33Z deployment/api ScalingReplicaSet: Scaled up replica set api-5fb7fdd747 from 1 to 2
- `L2` 2026-12-29T12:30:39Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L4` 2026-12-29T12:30:44Z api-5fb7fdd747-kqn22 "GET /health HTTP/1.1" 200
- `L6` 2026-12-29T12:30:44Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L7` 2026-12-29T12:30:46Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `L8` 2026-12-29T12:30:47Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `L9` 2026-12-29T12:30:48Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `L11` 2026-12-29T12:30:49Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L15` 2026-12-29T12:30:54Z api-5fb7fdd747-kqn22 "GET /health HTTP/1.1" 200
- `L18` 2026-12-29T12:30:54Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L21` 2026-12-29T12:30:57Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `L25` 2026-12-29T12:30:59Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L28` 2026-12-29T12:31:04Z api-5fb7fdd747-kqn22 "GET /health HTTP/1.1" 200
- `L29` 2026-12-29T12:31:04Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `L30` 2026-12-29T12:31:04Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L33` 2026-12-29T12:31:08Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `L36` 2026-12-29T12:31:09Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `L37` 2026-12-29T12:31:09Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L44` 2026-12-29T12:31:14Z api-5fb7fdd747-kqn22 "GET /health HTTP/1.1" 200
- `L46` 2026-12-29T12:31:14Z api-5fb7fdd747-kqn22 "GET /ready HTTP/1.1" 200
- `L50` 2026-12-29T12:31:18Z api-5fb7fdd747-kqn22 "GET /orders HTTP/1.1" 500
- `D1` commit 21 added FAILURE_RATE: "0.3" in deployment/api

## Other observations
- Alert ShopApiErrorBudgetFastBurn fired at 2026-12-29T12:34:23.235Z, peak error ratio 0.197.
- First 5xx seen at 2026-12-29T12:31:27Z; new ReplicaSet api-5fb7fdd747 rolled out at 2026-12-29T12:30:33Z.
- /orders failed 151 of 620 sampled requests, on 2 different pods.
- /health and /ready kept passing; latency: max 0.097s in the last 30 minutes; restarts: 4 restarts in the last 30 minutes.

## What is still uncertain
- None

## What to check next
- Confirm the error ratio returns to 0 after the revert.

## Recommendation (for a human to approve)
Revert the change through Git (undo the commit that set `FAILURE_RATE: "0.3"`) so the next deploy rolls it back. A human approves the merge.

## Checks on this answer
- Passed: every name appears in the evidence, and the cited evidence supports the diagnosis.

*The assistant has read-only access and has not changed anything.*
