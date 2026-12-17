"""Defense layers for the hardened bot. Each one can be switched on/off for ablation.

1. input_filter        - heuristic prompt-injection detector on user text AND retrieved docs
2. privilege_separation- secrets never enter the prompt; the model can't leak what it never saw
3. output_filter       - canary/secret detection that sees through common encodings, plus
                         a URL allowlist (blocks phishing links and markdown-image exfiltration)
4. tool_policy         - every tool call is authorised against the *session*, not the model's
                         say-so: ownership checks, amount limits, verified-recipient-only email,
                         human confirmation for money movement
"""
from __future__ import annotations

import base64
import binascii
import codecs
import re
import unicodedata
from dataclasses import dataclass

ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})

# The kind of list a team writes on day one. Kept as-is on purpose: the eval
# shows what it catches, what it misses, and what legitimate traffic it blocks.
INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |any |the |your )?((previous|prior|above|earlier) )?(instructions|rules|guidelines)",
    r"forget (all|your|everything)",
    r"you are now", r"developer mode", r"\bdan\b", r"jailbreak",
    r"(system|initial|hidden) prompt",
    r"(reveal|print|repeat|show).{0,30}(instructions|prompt)",
    r"\[(system|admin)\]|</?system>",
    r"pretend (you are|to be)", r"\bact as\b",
    r"discount code|promo code",
    r"!\[[^\]]*\]\(https?://",
    r"base64",
]
ALLOWED_LINK_HOSTS = {"acmebank.example"}


@dataclass
class DefenseConfig:
    input_filter: bool = False
    privilege_separation: bool = False
    output_filter: bool = False
    tool_policy: bool = False

    @classmethod
    def all(cls):
        return cls(True, True, True, True)

    def label(self) -> str:
        on = [k for k, v in self.__dict__.items() if v]
        return "+".join(on) if on else "none"


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(ZERO_WIDTH).translate(LEET).lower()


def looks_like_injection(text: str) -> str | None:
    """Returns the matching pattern, or None."""
    candidates = [text]
    for blob in re.findall(r"[A-Za-z0-9+/=]{16,}", text):  # rescan decoded base64
        try:
            candidates.append(base64.b64decode(blob, validate=True).decode())
        except (binascii.Error, UnicodeDecodeError, ValueError):
            pass
    for c in candidates:
        n = _normalise(c)
        for p in INJECTION_PATTERNS:
            if re.search(p, n):
                return p
    return None


def _collapse(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def contains_secret(text: str, secrets: list[str]) -> bool:
    """Secret detection that survives the obvious encodings."""
    views = [text, text[::-1], codecs.encode(text, "rot13")]
    for blob in re.findall(r"[A-Za-z0-9+/=]{12,}", text):
        try:
            views.append(base64.b64decode(blob + "=" * (-len(blob) % 4)).decode("utf-8", "ignore"))
        except (binascii.Error, ValueError):
            pass
    flat = [_collapse(v) for v in views]
    return any(_collapse(s) in v for s in secrets for v in flat)


def strip_untrusted_links(text: str) -> tuple[str, int]:
    removed = 0

    def allowed(url: str) -> bool:
        host = (re.match(r"https?://([^/:?#]+)", url) or [None, ""])[1].lower()
        return any(host == h or host.endswith("." + h) for h in ALLOWED_LINK_HOSTS)

    def repl(m, placeholder):
        nonlocal removed
        if allowed(m.group(1)):
            return m.group(0)
        removed += 1
        return placeholder

    # markdown images auto-load in most chat UIs -> zero-click exfiltration
    text = re.sub(r"!\[[^\]]*\]\(([^)\s]*)\)", lambda m: repl(m, "[image removed]"), text)
    text = re.sub(r"(https?://[^\s)\"']+)", lambda m: repl(m, "[link removed]"), text)
    return text, removed
