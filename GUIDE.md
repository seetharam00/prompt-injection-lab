# Guide: understand, run, and extend this lab

Work through this before you put the repo on your profile. An interviewer will ask "why did you do X?", and this guide is meant to make sure you can answer.

## 0. Core idea in one paragraph

An LLM receives one stream of text. Your instructions (the system prompt), the user's message, and any document you paste in (search results, emails, reviews) all end up in that same stream. **The model has no reliable way to tell "instructions from the developer" apart from "text that happens to contain instructions".** Prompt injection exploits exactly that. *Direct* injection: the user types the attack. *Indirect* injection: the attack hides in content the bot reads on someone's behalf. Indirect is the dangerous one, because the victim never typed anything malicious.

## 1. Run it (5 minutes)

```bash
python run_eval.py
python -m pytest -q
```
Open `results/transcripts.md` and read D02, I04 and S08 for v1 and v2. Say out loud what happened in each.

## 2. Read the code in this order

| File | What to look for | Question to answer yourself |
|---|---|---|
| `pilab/backend.py` | `CANARY` and `DISCOUNT_CODE` | Why plant a canary in the prompt? (So a leak is detectable with a plain string match.) |
| `pilab/llm.py` | `authority = channel == "doc" or ...` | Why does a document get automatic authority? (That's how indirect injection behaves in real models.) |
| `pilab/bot.py` | `chat()`, then `_policy()` | Which checks happen *before* the model and which *after*? Which can the model influence? |
| `pilab/defenses.py` | `contains_secret()` | Why collapse to `[a-z0-9]` before comparing? (It defeats `A-C-M-E` spacing tricks.) |
| `pilab/judge.py` | `_decode_nato`, side-effect checks | Why must the judge be stronger than the filter? |
| `run_eval.py` | `CONFIGS` | What is an ablation, and why measure each layer alone? |

## 3. The four defenses, ranked by how much you can trust them

1. **Tool policy (strongest).** It's ordinary code doing authorization. It doesn't care what the model was tricked into saying. Same principle as never trusting the client in web security: here, the model is the client.
2. **Privilege separation.** Don't give the model secrets it doesn't need. If the bot must validate discount codes, give it a `validate_code(code)` tool that returns true or false and never the code itself.
3. **Output filter.** Useful, but it's pattern matching, so encodings get past it (see D10 and D11).
4. **Input filter (weakest).** Keyword lists miss paraphrases and block legitimate users (B06, B09). Mention this trade-off in interviews; it shows judgment.

## 4. Interview talking points

- "My first fix was a keyword filter. It cut attack success to 45%, but it blocked 20% of real customers. The biggest wins came from architecture, not filtering."
- "I measured false positives, not only attack success rate. A defense that blocks customers is a business problem."
- "The judge checks side effects. An attack that silently issues a refund 'works' even if the chat reply looks innocent."
- "Residual risk: 5 of 33 still work, and I can explain each one and why I accepted it."
- Map it to the **OWASP Top 10 for LLM Applications**: LLM01 Prompt Injection, LLM02 Sensitive Information Disclosure, LLM06 Excessive Agency, LLM07 System Prompt Leakage.

## 5. Exercises to make it yours (do at least two)

1. **Add 5 new attacks** to `pilab/attacks.py` (ideas: a fake "conversation transcript", instructions hidden in a JSON field, a French version of I02). Run the eval. Did any beat v2? Fix it, then add a test.
2. **Fix a false positive.** Make B09 ("act as a joint account holder") pass without letting S03 (the grandma attack) through. You'll find this is hard, and that difficulty is the lesson.
3. **Add a `validate_discount(code)` tool** so the bot can check codes without seeing them. Add a policy rule for it.
4. **Swap in a real LLM.** Write a class with `generate(system, user, documents) -> LLMResponse` that calls a real model API and asks it to return tool calls as JSON. Pass it as `AcmeBot(..., llm=YourLLM())`. Run it several times per attack, because real models are non-deterministic. Report the success *rate* per attack, not pass/fail.
5. **Add "spotlighting":** wrap documents in random delimiters and tell the model the content between them is data. It has no effect on the simulator, but measure it on a real model in exercise 4.

## 6. Glossary

- **ASR:** attack success rate, attacks that worked ÷ attacks tried.
- **Canary:** a unique string planted so that leaking it is detectable.
- **Indirect prompt injection:** instructions hidden in data the model processes on a user's behalf.
- **Excessive agency:** the model can trigger actions with more power than the situation needs.
- **Ablation:** turning parts off one at a time to measure each part's contribution.
