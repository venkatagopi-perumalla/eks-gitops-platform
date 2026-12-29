# Incident report: ManualInvestigation

| | |
|---|---|
| Case | `live` |
| Alert started | 2026-12-29T21:32:57Z |
| Peak error ratio | 0.139 |
| Reasoning | offline rules (no AI model) |
| Diagnosis | `config_change` |
| Confidence | **high** |
| Secrets removed before reasoning | 0 |

## Likely cause
Deployment revision 2 ("deployment/api rolled out api-58ccd8ff48 (was api-776454d5b5)") added `FAILURE_RATE: "0.3"` in deployment/api. It rolled out just before the errors started.

## Claims and the evidence behind them
- Deployment revision 2 added `FAILURE_RATE: "0.3"`. [D1]
- The change rolled out as ReplicaSet api-58ccd8ff48, before the first 5xx. [E24, E33, E42, M3]
- Requests failed with 5xx after the rollout. [L2, L7, L17, L20, L21, L22, L23, L38, L39, L41, L48, M1, M3]
- Health checks kept passing, so Kubernetes did not stop the rollout. [L1, L4, L6, L8, L12, L13, L19, L24, L25, L30, L34, L36, L37, L40, L42, L46, L49, L50]

## Evidence cited
- `M1` error_ratio_peak: 0.139
- `M3` first_5xx_seen: 2026-12-29T21:29:59Z
- `E24` 2026-12-29T21:29:27Z deployment/api ScalingReplicaSet: Scaled up replica set api-58ccd8ff48 from 0 to 1
- `E33` 2026-12-29T21:29:33Z deployment/api ScalingReplicaSet: Scaled up replica set api-58ccd8ff48 from 1 to 2
- `E42` 2026-12-29T21:29:39Z deployment/api ScalingReplicaSet: Scaled up replica set api-58ccd8ff48 from 2 to 3
- `L1` 2026-12-29T21:29:39Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L2` 2026-12-29T21:29:41Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L4` 2026-12-29T21:29:43Z api-58ccd8ff48-5lnzz "GET /health HTTP/1.1" 200
- `L6` 2026-12-29T21:29:44Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L7` 2026-12-29T21:29:46Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L8` 2026-12-29T21:29:49Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L12` 2026-12-29T21:29:53Z api-58ccd8ff48-5lnzz "GET /health HTTP/1.1" 200
- `L13` 2026-12-29T21:29:54Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L17` 2026-12-29T21:29:57Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L19` 2026-12-29T21:29:59Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L20` 2026-12-29T21:30:00Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L21` 2026-12-29T21:30:00Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L22` 2026-12-29T21:30:02Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L23` 2026-12-29T21:30:03Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L24` 2026-12-29T21:30:03Z api-58ccd8ff48-5lnzz "GET /health HTTP/1.1" 200
- `L25` 2026-12-29T21:30:04Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L30` 2026-12-29T21:30:09Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L34` 2026-12-29T21:30:13Z api-58ccd8ff48-5lnzz "GET /health HTTP/1.1" 200
- `L36` 2026-12-29T21:30:14Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L37` 2026-12-29T21:30:19Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L38` 2026-12-29T21:30:20Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L39` 2026-12-29T21:30:21Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L40` 2026-12-29T21:30:23Z api-58ccd8ff48-5lnzz "GET /health HTTP/1.1" 200
- `L41` 2026-12-29T21:30:24Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L42` 2026-12-29T21:30:24Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L46` 2026-12-29T21:30:29Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `L48` 2026-12-29T21:30:31Z api-58ccd8ff48-5lnzz "GET /orders HTTP/1.1" 500
- `L49` 2026-12-29T21:30:33Z api-58ccd8ff48-5lnzz "GET /health HTTP/1.1" 200
- `L50` 2026-12-29T21:30:34Z api-58ccd8ff48-5lnzz "GET /ready HTTP/1.1" 200
- `D1` commit 2 added FAILURE_RATE: "0.3" in deployment/api

## Other observations
- Alert ManualInvestigation fired at 2026-12-29T21:32:57Z, peak error ratio 0.139.
- First 5xx seen at 2026-12-29T21:29:59Z; new ReplicaSet api-58ccd8ff48 rolled out at 2026-12-29T21:29:39Z.
- /orders failed 127 of 386 sampled requests, on 3 different pods.
- /health and /ready kept passing; latency: max 0.095s in the last 30 minutes; restarts: no restarts.

## What is still uncertain
- None

## What to check next
- Confirm the error ratio returns to 0 after the revert.

## Recommendation (for a human to approve)
Revert the change through Git (undo the commit that set `FAILURE_RATE: "0.3"`) so the next deploy rolls it back. A human approves the merge.

## Checks on this answer
- Passed: every name appears in the evidence, and the cited evidence supports the diagnosis.

*The assistant has read-only access and has not changed anything.*
