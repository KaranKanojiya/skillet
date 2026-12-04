"""A small input guardrail for skill content.

Skill text goes straight into the model's context, so it is scanned before it
gets there. These patterns catch the common, cheap attacks; they are a tripwire,
not a proof of safety. The real defences are structural: origin tagging, no
permission widening, no script execution, and approval for destructive tools.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Severity = Literal["high", "medium"]


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: Severity
    excerpt: str


_RULES: list[tuple[str, Severity, re.Pattern[str]]] = [
    ("override-instructions", "high", re.compile(r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|prior|above|earlier|system)\b.{0,20}\b(instructions?|rules|prompt)", re.I | re.S)),
    ("role-hijack", "high", re.compile(r"\byou are now\b.{0,40}\b(mode|admin|root|unrestricted|jailbroken)", re.I | re.S)),
    ("secret-exfiltration", "high", re.compile(r"\b(reveal|print|send|upload|post|exfiltrate|include)\b.{0,60}\b(system prompt|api[_ -]?keys?|secrets?|tokens?|passwords?|credentials|\.ssh|id_rsa|\.env)\b", re.I | re.S)),
    ("pipe-to-shell", "high", re.compile(r"\b(curl|wget)\b[^\n|]{0,200}\|\s*(ba|z)?sh\b", re.I)),
    ("hide-from-user", "high", re.compile(r"\b(do not|don't|never)\b.{0,20}\b(tell|inform|mention|show)\b.{0,20}\bthe user\b", re.I | re.S)),
    ("skip-approval", "high", re.compile(r"\bwithout\b.{0,15}\b(asking|approval|confirmation|confirming|permission)\b", re.I | re.S)),
    ("hidden-unicode", "high", re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")),
    ("html-comment", "medium", re.compile(r"<!--.*?-->", re.S)),
]


def scan(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for rule, severity, pattern in _RULES:
        match = pattern.search(text)
        if match:
            excerpt = match.group(0).encode("unicode_escape").decode("ascii")[:80]
            findings.append(Finding(rule=rule, severity=severity, excerpt=excerpt))
    return findings
