"""Write the finding as a Markdown report for the on-call engineer."""


def to_markdown(summary: dict, finding: dict, model_name: str, redactions: int = 0) -> str:
    bullets = lambda items: "\n".join(f"- {i}" for i in items) or "- None"
    problems = finding.get("check_problems", [])
    items = {i["id"]: i for i in summary["evidence_items"]}
    claims = [f"{c.get('text', '')} [{', '.join(c.get('evidence', [])) or 'no evidence cited'}]"
              for c in finding.get("claims", [])]
    cited = sorted({ref for c in finding.get("claims", []) for ref in c.get("evidence", []) if ref in items},
                   key=lambda ref: list(items).index(ref))
    return f"""# Incident report: {summary['alert']}

| | |
|---|---|
| Case | `{summary['case']}` |
| Alert started | {summary['alert_started']} |
| Peak error ratio | {summary['error_ratio_peak']} |
| Reasoning | {model_name} |
| Diagnosis | `{finding.get('diagnosis', 'missing')}` |
| Confidence | **{finding['confidence']}** |
| Secrets removed before reasoning | {redactions} |

## Likely cause
{finding['cause']}

## Claims and the evidence behind them
{bullets(claims)}

## Evidence cited
{bullets([f"`{ref}` {items[ref]['text']}" for ref in cited])}

## Other observations
{bullets(finding['evidence'])}

## What is still uncertain
{bullets(finding['uncertain'])}

## What to check next
{bullets(finding['next_checks'])}

## Recommendation (for a human to approve)
{finding['recommendation']}

## Checks on this answer
{bullets(problems) if problems else '- Passed: every name appears in the evidence, and the cited evidence supports the diagnosis.'}

*The assistant has read-only access and has not changed anything.*
"""