# Bedrock notes (Day 8)

Date: 25 December 2026. Region: eu-north-1. Account verified on first use.

| Attempt | Model | Result |
|---|---|---|
| 1 | eu.anthropic.claude-haiku-5-5 | Refused: not available for this account (not charged) |
| 2 | eu.anthropic.claude-haiku-4-5-20251001-v1:0 | Refused until the Anthropic use case form was submitted |
| 3 | Haiku 4.5, max_tokens 800 | Answer cut off mid-JSON; the safe-answer check turned it into "unknown, low" |
| 4 | Haiku 4.5, max_tokens 2000, stricter prompt | Case A: high. Case B: medium |

Price (eu-north-1, from the Bedrock console): $1.10 per million input tokens, $5.50 per million output tokens.
Each run costs well under one cent. Inference routing: Geo (EU only).

Case B (no diff) with Haiku 4.5: did not name the commit (good), but assumed "a regression in the new image",
which the evidence does not show, and stated the uncertainty only indirectly.