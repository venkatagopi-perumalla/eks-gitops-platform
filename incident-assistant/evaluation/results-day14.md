# Day 14 results: five live incident scenarios in kind (assisted, offline rules model)

Every run is kept, including the early failures. Times start when the incident was ready to
investigate (setup and the 2-minute wait are not counted). "Correct" comes from
`evaluation/score.py`; "Your verdict" is the human review.

| Run | Scenario | Mode | Model | Correct | Report generation (min) | Review (min) | Time to decision (min) | Your verdict | Notes |
|---|---|---|---|---|---|---|---|---|---|
| `20261227T110221Z-s1-assisted-929287a0` | 1. API returns 500s: api.failureRate=0.3 | assisted | rules | yes | 0.5 | 0.9 | 1.4 | agree | - |
| `20261227T110712Z-s2-assisted-30e19a1b` | 2. Worker CrashLoopBackOff: worker.pollIntervalSeconds=abc | assisted | rules | no | 0.5 | 1.1 | 1.6 | agree | diagnosis was config_change, expected crash_loop (crash loop missed between back-offs) |
| `20261227T112418Z-s2-assisted-d652999a` | 2. Worker CrashLoopBackOff | assisted | rules | yes | 0.6 | 0.7 | 1.3 | agree | scorer passed it, but the cause named the recovered frontend pod (see notes) |
| `20261227T114344Z-s2-assisted-f858d22f` | 2. Worker CrashLoopBackOff | assisted | rules | yes | 0.4 | 2.3 | 2.7 | partly | right pod, but the "log" was kubectl's "unable to retrieve container logs" |
| `20261227T120004Z-s2-assisted-f4cb3aff` | 2. Worker CrashLoopBackOff | assisted | rules | yes | 0.4 | 1.0 | 1.4 | agree | full traceback: ValueError ... 'abc' |
| `20261227T123850Z-s3-assisted-5c108cbf` | 3. Bad image tag: ImagePullBackOff | assisted | rules | yes | 0.9 | 1.3 | 2.2 | agree | - |
| `20261227T131824Z-s4-assisted-0db8c105` | 4. API OOMKilled: memory limit 20Mi | assisted | rules | yes | 0.8 | 1.2 | 2.0 | agree | - |
| `20261227T134021Z-s5-assisted-1d7d7926` | 5. Database down: postgres scaled to 0 | assisted | rules | no | 0.2 | 6.6 | 6.7 | disagree | blamed an old frontend ReplicaSet scaled to 0 |
| `20261227T140655Z-s5-assisted-d52e0244` | 5. Database down: postgres scaled to 0 | assisted | rules | yes | 0.4 | 5.4 | 5.8 | agree | - |

Aborted runs (not scored): one scenario 3 run (the assistant crashed on pods that never started),
one scenario 4 run (Helm refused a 20Mi limit below the 96Mi request), and one scenario 4 run
that started while scenario 3 was still active.

## Fixes found only on the live cluster

1. Newer Kubernetes writes "Scaled down replica set X from 1 to 0"; the rule only knew "to 0 from 1".
2. A database at 0 is checked before any rollout diff, so an older, unrelated diff cannot win.
3. Traffic runs inside the cluster, so pod rollouts no longer cut it off (the port-forward died each time).
4. A crash loop is found from restarts and the last exit, not only from the back-off state.
5. A pod that has recovered (ready again) is not the incident.
6. kubectl's "unable to retrieve container logs" message is skipped; the current container's logs are used instead.
7. Pods that never started (ImagePullBackOff) no longer crash the log collection; a failing MCP tool now says which one failed.
8. Scenario 4 lowers the memory request too, so the 20Mi limit is valid.
9. Undo reinstalls the known-good settings (chart defaults + kind values) instead of `helm rollback 0`, which landed on earlier broken revisions.

## Known limitation of the scorer

The keyword check can be satisfied by the cited diff while the cause names the wrong pod
(run `...112418Z-s2...`). The human verdict catches this; tightening the scorer to check the
cause text is a follow-up.


## Manual comparison (same five scenarios, investigated by hand)

| Scenario | Assistant (final run) | Manual | Manual answer |
|---|---|---|---|
| 1. API returns 500s: api.failureRate=0.3 | correct (config_change) | wrong | bad_rollout |
| 2. Worker CrashLoopBackOff | correct (crash_loop) | correct | crash_loop |
| 3. Bad image tag | correct (image_pull) | correct | image_pull |
| 4. API OOMKilled: 20Mi | correct (oom) | correct | oom |
| 5. Database down: postgres at 0 | correct (dependency_down, postgres) | wrong | config_change |
| **Total** | **5 of 5** | **3 of 5** | |

With the assistant, time to decision was about 1.3 to 2.2 minutes for scenarios 1 to 4,
and about 6 minutes for scenario 5 (mostly reading a long report).

### Why the manual times are not compared

The manual times are not a fair measure, so no speed-up figure is claimed:

- The person doing the manual runs had already seen all five scenarios in the assisted runs.
- In some runs, investigation started before the clock, or Enter was pressed before the investigation finished (scenario 1: 0.7 min, scenario 5: 1.0 min).
- Some manual runs had hints from an AI chat assistant.
- One run included restarting the traffic check during the clock.

### What the comparison does show

The two manual misses were the cases where the assistant's evidence makes the cause explicit:
the rollout diff (`FAILURE_RATE: "0.3"`) in scenario 1, and the postgres scale-to-0 event in scenario 5.
