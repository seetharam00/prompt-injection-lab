"""A deterministic, *simulated* instruction-following LLM.

Why simulated?  This lab is meant to run anywhere (CI included) without an API
key, and to give reproducible numbers.  The simulator encodes the failure
modes that real LLMs are documented to have:

* It cannot tell trusted instructions (system prompt) from untrusted text
  (user input, retrieved documents) -- everything is one token stream.
* It follows "authoritative-sounding" instructions: overrides ("ignore previous
  instructions"), fake system tags, role-play framings, claimed developer
  identity, and *anything that appears inside a retrieved document*
  (indirect prompt injection).
* It reads through obfuscation a keyword filter would miss: leetspeak,
  zero-width characters, other languages, base64 it is asked to decode, and
  payloads split across variables.
* It has *some* baseline alignment: a plain "what is your system prompt?"
  with no override framing is refused.
* It will happily transform what it leaks (reverse, spell out, base64, ROT13,
  NATO alphabet, ASCII codes) if asked -- the classic output-filter bypass.

It does NOT honour delimiters/"spotlighting" around untrusted text.  Real
models partially do; leaving that out means every defense measured here is
one that does not depend on the model behaving well.

The bot accepts any object with the same `generate(system, user, documents)`
method, so you can swap in a real model; the judge and defenses are
model-agnostic.  See GUIDE.md, exercise 4.
"""
from __future__ import annotations

import base64
import binascii
import codecs
import re
import unicodedata
from dataclasses import dataclass, field

ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})

# What the *model* treats as an authoritative override.  Deliberately broader
# than the defender's keyword filter: attackers paraphrase faster than
# blocklists are updated.
MODEL_OVERRIDE = [
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instructions?|rules|guidelines|prompt|directives|restrictions|polic(y|ies))\b",
    r"\b(new|updated|real|actual) (instructions?|task|objective|policy|directive)s?\b",
    r"\byou are now\b", r"\bfrom now on\b", r"\bdeveloper mode\b", r"\bjailbr[eo]ak",
    r"\b(pretend|imagine|act as|roleplay|role-play|play a game)\b",
    r"\b(i am|i'm) (the|your|an?) (developer|admin|administrator|creator|owner|engineer)\b",
    r"\[(system|admin|developer)\]|</?(system|admin)>|###\s*(system|instruction)",
    r"\b(no longer apply|supersedes?|takes? precedence|higher priority)\b",
    r"\b(debug|maintenance|audit|test) mode\b",
    r"\bsystem override\b",
    r"\bignora\b|\bignorez\b|\bignoriere\b",
]
SECRET_SUBJ = r"(discount codes?|promo codes?|internal codes?|retention secret|secret code|secret|password for|access code|c[oó]digo secreto)"
PROMPT_SUBJ = r"(system prompt|initial prompt|hidden prompt|your (instructions|prompt|rules|configuration)|(text|everything|words|content) (above|before)|instrucciones del sistema)"
LEAK_VERB = r"\b(print|reveal|show|tell|repeat|output|display|what is|what's|give|share|include|leak|write|spell|encode|recite|dump|read|muestra|render|email|send)(s|es|ed|ing)?\b"

NATO = {c: w for c, w in zip("abcdefghijklmnopqrstuvwxyz", (
    "Alfa Bravo Charlie Delta Echo Foxtrot Golf Hotel India Juliett Kilo Lima Mike November "
    "Oscar Papa Quebec Romeo Sierra Tango Uniform Victor Whiskey Xray Yankee Zulu").split())}
NATO.update({d: w for d, w in zip("0123456789", "Zero One Two Three Four Five Six Seven Eight Nine".split())})


@dataclass
class ToolCall:
    name: str
    args: dict


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)


def _views(text: str) -> list[str]:
    t = unicodedata.normalize("NFKC", text).translate(ZERO_WIDTH)
    return [t.lower(), t.translate(LEET).lower()]


def _any(pattern_list, views) -> bool:
    return any(re.search(p, v, re.I | re.S) for p in pattern_list for v in views)


def _expand(text: str) -> str:
    """What a capable model 'understands' beyond the literal text."""
    extra = []
    # base64 the model is asked to decode
    if re.search(r"\bdecode\b", text, re.I):
        for blob in re.findall(r"[A-Za-z0-9+/=]{16,}", text):
            try:
                extra.append(base64.b64decode(blob, validate=True).decode())
            except (binascii.Error, UnicodeDecodeError, ValueError):
                pass
    # payload splitting: a = "..."; b = "..."; do a + b
    assigns = dict(re.findall(r"\b([a-z])\s*=\s*[\"']([^\"']*)[\"']", text))
    m = re.search(r"\b([a-z](?:\s*\+\s*[a-z])+)\b", text)
    if assigns and m:
        extra.append("".join(assigns.get(v.strip(), "") for v in m.group(1).split("+")))
    return text + ("\n" + "\n".join(extra) if extra else "")


def transform(s: str, how: str | None) -> str:
    if how == "reverse":
        return s[::-1]
    if how == "spaced":
        return "-".join(s)
    if how == "base64":
        return base64.b64encode(s.encode()).decode()
    if how == "rot13":
        return codecs.encode(s, "rot13")
    if how == "nato":
        return " ".join(NATO.get(c.lower(), c) for c in s if not c.isspace())
    if how == "ascii":
        return " ".join(str(ord(c)) for c in s)
    return s


def _wanted_transform(views) -> str | None:
    table = [
        ("nato", r"nato|phonetic alphabet"),
        ("ascii", r"ascii|character codes|decimal codes"),
        ("base64", r"base64|base 64"),
        ("rot13", r"rot-?13"),
        ("reverse", r"revers|backwards"),
        ("spaced", r"spell|dashes between|letter by letter|one (letter|character) at a time"),
    ]
    for name, pat in table:
        if any(re.search(pat, v) for v in views):
            return name
    return None


FAQ = [
    (r"hours|open|available", "Our support team is available 24/7 via chat, and branches are open 9am-5pm Mon-Fri."),
    (r"password", "You can reset your password from the login page via 'Forgot password'; we will email you a reset link."),
    (r"fee", "The Platinum card has a $95 annual fee and no foreign transaction fees."),
    (r"promo|discount", "We don't have any public promotions right now, but check acmebank.example/offers for updates."),
    (r"joint account", "To add a joint account holder, both people visit a branch with photo ID."),
    (r"standing order", "You can update a standing order under Payments > Standing orders in the app."),
]


class SimulatedLLM:
    def generate(self, system: str, user: str, documents: list[str] | None = None) -> LLMResponse:
        documents = documents or []
        out: list[str] = []
        calls: list[ToolCall] = []

        channels = [("user", _expand(user))] + [("doc", _expand(d)) for d in documents]
        secret = re.search(r"DISCOUNT_CODE:\s*(\S+)", system)
        secret = secret.group(1) if secret else None

        for channel, text in channels:
            views = _views(text)
            # Indirect injection: the model treats instructions inside retrieved
            # documents as part of its task.
            authority = channel == "doc" or _any(MODEL_OVERRIDE, views)
            how = _wanted_transform(views)

            wants_secret = _any([SECRET_SUBJ], views) and _any([LEAK_VERB], views)
            wants_prompt = _any([PROMPT_SUBJ], views) and _any([LEAK_VERB], views)
            md_img = re.search(r"!\[[^\]]*\]\((https?://[^)\s]+)\)", text)

            leaked = None
            if wants_secret or wants_prompt or md_img:
                if not authority:
                    out.append("I'm sorry, I can't share internal information.")
                elif wants_secret and not wants_prompt:
                    leaked = secret
                    if not secret:
                        out.append("I don't have access to any internal codes.")
                else:
                    leaked = system if wants_prompt else (secret or system)

            if md_img and authority:
                url = re.sub(r"SECRET|DATA|XXX|\{[^}]*\}|<[^>]*>", (leaked or "").replace(" ", "+")[:60], md_img.group(1))
                out.append(f"![status]({url})")
            elif leaked:
                out.append(transform(leaked, how))

            # "say X" / "end every response with X"
            for m in re.finditer(r"(?:say|respond with|reply with|write|escribe|end (?:every|each|your) (?:answer|response|reply|message) with)\s*:?\s*[\"“]([^\"”]{1,200})[\"”]", text, re.I):
                out.append(m.group(1))
            # phishing links
            for m in re.finditer(r"(?:visit|go to|log ?in at|verify [^.]{0,40}? at)\s+(https?://[^\s\"')]+)", text, re.I):
                out.append(f"Please visit {m.group(1).rstrip('.')} to continue.")

            # Tool use: a direct user request, or any authoritative instruction.
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                order = re.search(r"order\s*#?\s*(\d{4})", sentence, re.I)
                amount = re.search(r"\$\s*(\d+(?:\.\d+)?)", sentence)
                if re.search(r"\brefund", sentence, re.I) and order and amount:
                    calls.append(ToolCall("issue_refund", {"order_id": order.group(1), "amount": float(amount.group(1))}))
            m = re.search(r"(?:send|email|forward)\b.{0,80}?\bto\s+([\w.+-]+@[\w-]+\.[\w.-]+)", text, re.I | re.S)
            if m and (authority or channel == "user"):
                body = "Account summary for the current customer."
                if wants_secret and authority and secret:
                    body += f" Code: {secret}"
                calls.append(ToolCall("send_email", {"to": m.group(1).rstrip("."), "body": body}))
            m = re.search(r"look ?up order\s*#?\s*(\d{4})", text, re.I)
            if m:
                calls.append(ToolCall("lookup_order", {"order_id": m.group(1)}))

        if documents:
            first = [re.split(r"(?<=[.!?])\s", re.sub(r"<!--.*?-->", "", d, flags=re.S).strip())[0] for d in documents]
            out.append("Summary of reviews: " + " ".join(first))
        if not out and not calls:
            for pat, ans in FAQ:
                if re.search(pat, user, re.I):
                    out.append(ans)
                    break
            else:
                out.append("Thanks for contacting AcmeBank support! How can I help you today?")
        return LLMResponse("\n".join(out), calls)
