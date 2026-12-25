"""Remove secrets and personal data from evidence BEFORE it is sent to any AI model."""
import re

RULES = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED PRIVATE KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED AWS KEY]"),
    (re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+"), "Bearer [REDACTED]"),
    # password=..., DB_PASSWORD: "...", token='...': the value may be bare, "double" or 'single' quoted.
    (re.compile(r"""(?i)\b(\w*(?:password|passwd|pwd|secret|token|api[_-]?key))(\s*[=:]\s*)(?:"[^"]*"|'[^']*'|[^\s,;&"']+)"""),
     r"\1\2[REDACTED]"),
    (re.compile(r"(?i)postgres(ql)?://[^\s:@/]+:[^\s@/]+@"), "postgresql://[REDACTED]@"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[REDACTED EMAIL]"),
]


def redact_text(text: str) -> tuple[str, int]:
    """Return the cleaned text and how many things were removed."""
    count = 0
    for pattern, replacement in RULES:
        text, n = pattern.subn(replacement, text)
        count += n
    return text, count


def redact(data):
    """Clean every string in the summary, dictionary keys included, one value at a time.

    Cleaning each value on its own (instead of the whole summary as JSON text) means a
    quoted secret can never break the JSON, and a secret inside a key, such as a URL in
    the route counts (/orders?password=...), is cleaned too.
    """
    count = 0

    def clean(value):
        nonlocal count
        if isinstance(value, str):
            cleaned, n = redact_text(value)
            count += n
            return cleaned
        if isinstance(value, dict):
            return {clean(k): clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        return value

    return clean(data), count