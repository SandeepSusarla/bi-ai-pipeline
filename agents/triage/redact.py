"""Removes anything that looks like a secret from text, before it leaves this machine.

The failure callback already replaced the values of secret environment variables. This second pass
finds secrets by their shape, so it also catches one that was never in the environment.
"""

import re

MASK = "***"

PATTERNS = [
    # Whole private keys, also when the log cut off the end.
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S
    ),
    re.compile(r"\bsk-ant-[\w-]+"),  # Anthropic
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),  # AWS access key
    re.compile(r"https://hooks\.slack\.com/\S+"),
    re.compile(r"\bxox[a-z]-[\w-]+"),  # Slack token
    re.compile(r"\bgh[pousr]_\w{20,}"),  # GitHub token
    re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*"),  # JSON Web Token (Snowflake key-pair sign-in)
    re.compile(r"[\w-]+(?:\.[\w-]+)*\.snowflakecomputing\.com"),  # our account address
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),  # email
    re.compile(r"\b[0-9a-fA-F]{32,}\b"),  # hashes: customer keys, salts
]
# postgresql://user:password@host
URL_PASSWORD = re.compile(r"(\w+://[^\s:/@]+:)[^\s@]+(@)")
# password=..., "api_key": "...", PARTNER_HASH_SALT: ...
NAMED = re.compile(
    r"((?:password|passwd|passphrase|pwd|secret|token|api[_-]?key|salt|webhook)\w*[\"']?\s*[=:]\s*)"
    r"[\"']?[^\s\"',;}]+[\"']?",
    re.IGNORECASE,
)


def redact(text: str) -> str:
    text = URL_PASSWORD.sub(rf"\1{MASK}\2", text)
    for pattern in PATTERNS:
        text = pattern.sub(MASK, text)
    return NAMED.sub(rf"\1{MASK}", text)
