"""The 'brain' of the assistant. Three choices:

- rules:   fixed rules written in Python. Free, offline, the same answer every time.
- fake:    a fake chat model that returns a prepared answer. Used only in tests.
- bedrock: Claude on Amazon Bedrock (added on Day 8).

Every model returns the same shape: a Finding dictionary.
"""
import json
import os
import re

PROMPT = """You are an SRE investigating a production incident.
Use ONLY the evidence below. Do not invent commits, settings or log lines.
If the evidence does not show what changed, say so and list what to check next.
Never suggest changing the cluster directly; recommend changes through Git for a human to approve.

Every item in evidence_items has an id (A1, M1, E1, L1, D1, P1, V1).
Each claim you make must cite the ids of the items that support it, one id per entry (write "L1", "L2", never "L1-L8").
Be concise: at most 4 claims, and at most 4 items in each of evidence, uncertain and next_checks.
Keep each string to one short sentence.

Reply with JSON only, with these keys:
diagnosis (one of: config_change, bad_rollout, crash_loop, image_pull, oom, dependency_down, unknown),
cause (string), confidence ("high", "medium" or "low"),
claims (list of {{"text": string, "evidence": list of ids}}),
evidence (list of strings), uncertain (list of strings), next_checks (list of strings), recommendation (string).

EVIDENCE:
{evidence}
"""


def ids(s: dict, kind: str, *words: str) -> list[str]:
    """Ids of evidence items of one kind whose text contains any of the words (all items if no words)."""
    return [i["id"] for i in s["evidence_items"]
            if i["kind"] == kind and (not words or any(w in i["text"] for w in words))]


def crash_looping(pod: dict) -> bool:
    """A crash loop even when the pod is not in back-off at this moment: it is not ready, it restarted
    at least twice, and its last run ended with an error. A pod that is ready again has recovered."""
    return not pod.get("ready") and int(pod.get("restarts") or 0) >= 2 and pod.get("last_terminated") == "Error"


class RulesModel:
    """Offline reasoning with fixed rules. No AI model is called."""

    name = "offline rules (no AI model)"

    def _no_errors(self, s: dict) -> dict | None:
        """Nothing to explain: no errors at all, or errors that have already stopped. Do not guess a cause."""
        now = s.get("error_ratio_now")
        stopped = now is not None and float(now) == 0 and float(s.get("error_ratio_peak") or 0) > 0
        if not stopped and (ids(s, "log", '" 5') or float(s.get("error_ratio_peak") or 0) > 0):
            return None
        if stopped:
            cause = "Requests failed earlier in the window, but the error ratio is back to 0 now, so there is no active incident."
            claim = "The error ratio peaked earlier and is 0 now."
            uncertain = ["What caused the earlier errors: investigate them while the alert is firing, or widen the window."]
        else:
            cause = "No requests failed in the evidence window, so there is no incident to explain."
            claim = "The error ratio stayed at 0 and no 5xx responses were seen."
            uncertain = ["Whether the problem has already stopped, or happened before the 30-minute window."]
        return {
            "diagnosis": "unknown",
            "cause": cause,
            "confidence": "low",
            "claims": [{"text": claim, "evidence": ids(s, "metric", "error_ratio_peak", "error_ratio_now", "first_5xx_seen")}],
            "evidence": [f"Peak error ratio {s['error_ratio_peak']}; now {now if now is not None else 'not collected'}; first 5xx: {s['first_5xx_seen']}.",
                         f"Latency: {s['latency']}; restarts: {s['restarts']}."],
            "uncertain": uncertain,
            "next_checks": ["Confirm the alert is still firing, and widen the time window if it is not."],
            "recommendation": "No action. A human decides whether to close the alert.",
        }

    def analyse(self, s: dict) -> dict:
        pod_answer = self._pod_problem(s)
        if pod_answer:
            return pod_answer
        no_errors = self._no_errors(s)
        if no_errors:
            return no_errors
        orders = s["routes"].get("/orders", {})
        health_ok = all(s["routes"].get(r, {}).get("errors_5xx", 0) == 0 for r in ("/health", "/ready"))
        roll = s["rollout"]
        errors = ids(s, "log", '" 5') + ids(s, "metric", "error_ratio_peak", "first_5xx_seen")
        rollout = ids(s, "event", "Scaled up replica set")
        health = ids(s, "log", "/health", "/ready")
        evidence = [
            f"Alert {s['alert']} fired at {s['alert_started']}, peak error ratio {s['error_ratio_peak']}.",
            f"First 5xx seen at {s['first_5xx_seen']}; new ReplicaSet {roll['new_replicaset']} rolled out at {roll['rollout_time']}.",
            f"/orders failed {orders.get('errors_5xx', 0)} of {orders.get('requests', 0)} sampled requests, on {len(orders.get('pods_with_errors', []))} different pods.",
            f"/health and /ready {'kept passing' if health_ok else 'also failed'}; latency: {s['latency']}; restarts: {s['restarts']}.",
        ]
        # A whole deployment at 0 (for example the database) is checked before any rollout diff, because
        # an older, unrelated diff would otherwise win.
        down = self._scaled_to_zero(s)
        if down:
            event_ids, name = down
            return {
                "diagnosis": "dependency_down",
                "cause": f"Deployment {name} was scaled to 0, so the service that depends on it cannot work.",
                "confidence": "medium",
                "claims": [{"text": f"{name} was scaled down to 0 replicas.", "evidence": event_ids},
                           {"text": "Requests are failing.", "evidence": errors}],
                "evidence": evidence,
                "uncertain": [f"Who scaled {name} to 0, and why."],
                "next_checks": [f"Check the change history for {name} (Git, Argo CD, audit logs)."],
                "recommendation": f"Restore {name} to its normal replica count through Git. A human decides.",
            }
        change = s["change"]
        if change and change["added_settings"]:
            settings = ", ".join(f"`{a}`" for a in change["added_settings"])
            synced = roll["synced_revision"]  # only set when Argo CD history is in the evidence
            label = "Commit" if synced else "Deployment revision"
            undo = f"`git revert {change['commit']}`" if synced else f"undo the commit that set {settings}"
            return {
                "diagnosis": "config_change",
                "cause": f"{label} {change['commit']} (\"{change['subject']}\") added {settings} in {', '.join(change['files'])}. "
                         f"It rolled out just before the errors started.",
                "confidence": "high",
                "claims": [
                    {"text": f"{label} {change['commit']} added {settings}.", "evidence": ids(s, "diff")},
                    {"text": f"The change rolled out as ReplicaSet {roll['new_replicaset']}, before the first 5xx.",
                     "evidence": rollout + ids(s, "event", "Sync operation") + ids(s, "metric", "first_5xx_seen")},
                    {"text": "Requests failed with 5xx after the rollout.", "evidence": errors},
                    {"text": "Health checks kept passing, so Kubernetes did not stop the rollout.", "evidence": health},
                ],
                "evidence": evidence + ([f"Argo CD synced revision {synced} at the same time as the rollout."] if synced else []),
                "uncertain": [],
                "next_checks": ["Confirm the error ratio returns to 0 after the revert."],
                "recommendation": f"Revert the change through Git ({undo}) so the next deploy rolls it back. A human approves the merge.",
            }
        if roll["new_replicaset"]:
            return {
                "diagnosis": "bad_rollout",
                "cause": f"The errors started with the rollout of ReplicaSet {roll['new_replicaset']}. Only /orders fails, on every pod, "
                         "while health checks, latency and restarts are normal. This points to a change in what was deployed, not to infrastructure.",
                "confidence": "medium",
                "claims": [
                    {"text": f"ReplicaSet {roll['new_replicaset']} rolled out before the first 5xx.",
                     "evidence": rollout + ids(s, "metric", "first_5xx_seen")},
                    {"text": "Only /orders fails, on several pods.", "evidence": ids(s, "log", '/orders HTTP/1.1" 5')},
                    {"text": "Health checks, latency and restarts are normal.", "evidence": health + ids(s, "metric", "p95_latency", "pod_restarts")},
                ],
                "evidence": evidence,
                "uncertain": ["Which change in that rollout caused the errors: the evidence has no Git diff or Argo CD history."],
                "next_checks": [
                    "Open the Argo CD history for the shop application around the rollout time.",
                    "Run `git log -p -- helm/` for commits shortly before the rollout.",
                    f"Compare the environment and config of {roll['new_replicaset']} with {roll['old_replicaset']}.",
                ],
                "recommendation": f"Consider rolling back to ReplicaSet {roll['old_replicaset']} through Git and Argo CD while the cause is confirmed. A human decides.",
            }
        return {
            "diagnosis": "unknown", "cause": "The evidence does not point to a cause.", "confidence": "low",
            "claims": [], "evidence": evidence, "uncertain": ["No rollout, pod problem or change was found."],
            "next_checks": ["Widen the time window and check dependencies."], "recommendation": "Keep investigating. A human decides.",
        }

    @staticmethod
    def _pod_problem(s: dict) -> dict | None:
        """Crash loops, image pull errors and OOM kills show up in pod status."""
        for kind, field, values, why, fix in [
            ("image_pull", "waiting", ("ImagePullBackOff", "ErrImagePull"),
             "New pods cannot pull their image", "Fix the image tag in Git"),
            ("oom", "last_terminated", ("OOMKilled",),
             "Containers are killed for using more memory than their limit", "Raise the memory limit (or fix the leak) in Git"),
            ("crash_loop", "waiting", ("CrashLoopBackOff",),
             "A container keeps crashing at start-up", "Fix the setting that makes it crash, in Git"),
        ]:
            bad = [p for p in s.get("pods", []) if p.get(field) in values]
            if kind == "crash_loop":  # between back-offs the pod may be running or just stopped: count the restarts too
                bad += [p for p in s.get("pods", []) if p not in bad and crash_looping(p)]
            if not bad:
                continue
            pod_ids = ids(s, "pod", *[f"pod={p['pod']}" for p in bad])
            previous = ids(s, "previous_log", *[p["pod"] for p in bad])
            last_error = next((i["text"] for i in reversed(s["evidence_items"]) if i["id"] in previous), None)
            image = bad[0].get("image", "")
            return {
                "diagnosis": kind,
                "cause": f"{why} ({bad[0][field] or 'restarting'} on {len(bad)} pod(s), image {image})."
                         + (f" Last error before the restart: {last_error}" if last_error else ""),
                "confidence": "high" if kind != "crash_loop" or previous else "medium",
                "claims": [{"text": f"{bad[0][field] or 'Repeated restarts'} on {', '.join(p['pod'] for p in bad)}.", "evidence": pod_ids}]
                          + ([{"text": "The logs from before the restart show the error.", "evidence": previous}] if previous else [])
                          + ([{"text": "The change in the last rollout.", "evidence": ids(s, "diff")}] if ids(s, "diff") else []),
                "evidence": [f"{p['pod']}: {field}={p[field] or '-'}, last exit={p.get('last_terminated') or '-'}, restarts={p.get('restarts')}" for p in bad],
                "uncertain": [] if previous or kind != "crash_loop" else ["The crash reason: no logs from before the restart."],
                "next_checks": ["Compare the pod template of the new and old ReplicaSets."],
                "recommendation": f"{fix}, so the next deploy rolls it out. A human approves the merge.",
            }
        return None

    @staticmethod
    def _scaled_to_zero(s: dict):
        """A whole deployment scaled to 0 (for example the database), and not scaled back up after that.
        A rolling update also scales the OLD ReplicaSet to 0, but it scales up a NEW one: that is not "down".
        If the deployment still has a running pod, it is not down either (for example the old ReplicaSet
        kept serving while a new one failed). The newest scale-down is checked first.
        Kubernetes writes "Scaled down replica set X from 1 to 0" (newer) or "... X to 0 from 1" (older)."""
        items = s["evidence_items"]
        for n in reversed(range(len(items))):
            item = items[n]
            m = re.search(r"deployment/(\S+) ScalingReplicaSet: Scaled down replica set (\S+) (?:from \d+ )?to 0\b", item["text"])
            if not m:
                continue
            ups = [(k, re.search(r"Scaled up replica set (\S+)", i["text"])[1]) for k, i in enumerate(items)
                   if f"deployment/{m[1]} ScalingReplicaSet: Scaled up" in i["text"]]
            if any(rs != m[2] for _, rs in ups) or any(k > n for k, _ in ups):
                continue  # a rollout replaced it, or it came back up
            if any(i["kind"] == "pod" and f"pod={m[1]}-" in i["text"] and "phase=Running" in i["text"] for i in items):
                continue  # it still has a running pod
            return [item["id"]], m[1]
        return None


REQUIRED = ("cause", "confidence", "evidence", "uncertain", "next_checks", "recommendation")
LISTS = ("evidence", "uncertain", "next_checks")


def unreadable_answer(reason: str) -> dict:
    return {"diagnosis": "unknown", "cause": "The model's answer could not be read, so there is no diagnosis.",
            "confidence": "low", "claims": [], "evidence": [],
            "uncertain": [f"The model's reply could not be used: {reason}."],
            "next_checks": ["Read the evidence yourself, or run the investigation again."],
            "recommendation": "Investigate by hand. A human decides."}


def parse_answer(text: str) -> dict:
    try:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("there is no JSON object in it")
        answer = json.loads(text[start : end + 1])
        missing = [k for k in REQUIRED if k not in answer]
        if missing:
            raise ValueError(f"it is missing {', '.join(missing)}")
        wrong = [k for k in LISTS if not isinstance(answer[k], list)]
        if wrong:
            raise ValueError(f"{', '.join(wrong)} should be a list")
        return answer
    except ValueError as exc:
        return unreadable_answer(str(exc))


class ChatModel:
    """Wraps any LangChain chat model (the fake one in tests, Bedrock later)."""

    def __init__(self, chat, name: str):
        self.chat, self.name = chat, name

    def analyse(self, s: dict) -> dict:
        reply = self.chat.invoke(PROMPT.format(evidence=json.dumps(s, indent=2)))
        text = reply.content if isinstance(reply.content, str) else "".join(
            part.get("text", "") for part in reply.content if isinstance(part, dict)
        )
        # Debugging option: set ASSISTANT_SAVE_RAW=1 to save the model's raw reply (keep it off during tests).
        if os.environ.get("ASSISTANT_SAVE_RAW") == "1":
            os.makedirs("reports", exist_ok=True)
            with open("reports/last-model-reply.txt", "w", encoding="utf-8") as f:
                f.write(text)
        return parse_answer(text)


def fake_model(answer: dict) -> ChatModel:
    """A chat model that always returns `answer`. For tests only: free and offline."""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    return ChatModel(GenericFakeChatModel(messages=iter([AIMessage(content=json.dumps(answer))])), "fake model (tests)")


def bedrock_model() -> ChatModel:
    """Claude on Amazon Bedrock. Needs AWS credentials and model access (Day 8).

    The model id comes from the BEDROCK_MODEL_ID environment variable, for example an
    EU inference profile id shown by:  aws bedrock list-inference-profiles --region eu-north-1
    """
    from langchain_aws import ChatBedrockConverse

    model_id = os.environ.get("BEDROCK_MODEL_ID")
    if not model_id:
        raise SystemExit("Set BEDROCK_MODEL_ID first (see Day 8).")
    chat = ChatBedrockConverse(
        model=model_id,
        region_name=os.environ.get("AWS_REGION", "eu-north-1"),
        temperature=0,      # the same evidence should give the same answer
        max_tokens=2000,    # caps the cost of one call; 800 cut the JSON off (Day 8)
    )
    return ChatModel(chat, f"Claude on Amazon Bedrock ({model_id})")
