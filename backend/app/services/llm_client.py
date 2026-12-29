"""Unified LLM client with a resilient multi-provider fallback chain.

Order of preference (any provider without a configured key is skipped):

    Groq  ->  Gemini  ->  OpenRouter  ->  Cerebras

Groq and Cerebras share a generous free tier and are very fast, so a single
provider being rate-limited (HTTP 429) or briefly erroring no longer collapses
the screener / Ask-AI answers into a canned heuristic response: the next
provider in the chain is tried automatically.

Gemini, OpenRouter, and Cerebras are all called over plain REST (OpenAI-style
for the latter two) so no extra pip dependency is required. Groq keeps using its
official SDK because it is already a project dependency.
"""

import os
import re
from collections.abc import Callable

import requests

_groq_client = None

DEFAULT_GROQ_CHAT_MODEL = "openai/gpt-oss-120b"
DEFAULT_GROQ_FAST_MODEL = "openai/gpt-oss-20b"
GROQ_MODEL_FALLBACKS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")


def is_reasoning_model(model: str | None) -> bool:
    return bool(model) and "gpt-oss" in str(model)

# Providers we know how to call, in default preference order.
_PROVIDER_ORDER = ["groq", "gemini", "openrouter", "cerebras"]


def _env_key(name: str) -> str | None:
    """Return a non-empty env value, treating obvious placeholders as unset.

    Guards against half-filled keys such as a Gemini key that still has
    ``your_gemini_key`` pasted on the end.
    """
    value = (os.getenv(name) or "").strip()
    if not value:
        return None
    lowered = value.lower()
    if "your_" in lowered or lowered in {"changeme", "todo", "xxx"}:
        return None
    return value


def _get_groq():
    global _groq_client
    if _groq_client is None:
        api_key = _env_key("GROQ_API_KEY")
        if not api_key:
            return None
        from groq import Groq

        # No SDK retries: a 429 here is usually the daily token cap, and the
        # retry backoff only delayed the switch to the next model by ~15s.
        _groq_client = Groq(api_key=api_key, max_retries=0)
    return _groq_client


def groq_available() -> bool:
    return _env_key("GROQ_API_KEY") is not None


def gemini_available() -> bool:
    return _env_key("GEMINI_API_KEY") is not None


def openrouter_available() -> bool:
    return _env_key("OPENROUTER_API_KEY") is not None


def cerebras_available() -> bool:
    return _env_key("CEREBRAS_API_KEY") is not None


def _provider_available(provider: str) -> bool:
    return {
        "groq": groq_available,
        "gemini": gemini_available,
        "openrouter": openrouter_available,
        "cerebras": cerebras_available,
    }.get(provider, lambda: False)()


def _groq_chat(messages, temperature: float, max_tokens: int, model: str | None) -> str:
    client = _get_groq()
    if client is None:
        raise RuntimeError("GROQ_API_KEY is not set.")
    # Groq retired its Llama 3 models in 2026; gpt-oss-120b is the current
    # general-purpose model on the account. Override with GROQ_CHAT_MODEL.
    model = model or os.getenv("GROQ_CHAT_MODEL", DEFAULT_GROQ_CHAT_MODEL)
    # Each Groq model has its own daily token quota, so when one is rate
    # limited (429) or retired (404) the next model on the account still works.
    candidates = [model] + [m for m in GROQ_MODEL_FALLBACKS if m != model]
    last_exc: Exception | None = None
    for candidate in candidates:
        try:
            return _groq_complete(client, messages, temperature, max_tokens, candidate)
        except Exception as exc:  # noqa: BLE001
            status = getattr(exc, "status_code", None)
            # A bad request (400/401) fails the same on every model; rate
            # limits, retired models, server errors and dropped connections
            # (no status) are worth one try on the next model.
            if status is not None and status not in (404, 429, 500, 502, 503):
                raise
            print(f"[LLM] groq {candidate} unavailable ({status}), trying next Groq model")
            last_exc = exc
    raise last_exc or RuntimeError("no Groq model available.")


def _groq_complete(client, messages, temperature: float, max_tokens: int, model: str) -> str:
    extra: dict = {}
    if is_reasoning_model(model):
        # gpt-oss reasons before answering and those tokens count against the
        # completion budget; keep reasoning short and leave room for the reply.
        extra = {"extra_body": {"reasoning_effort": "low"}}
        max_tokens = max_tokens + 600
    completion = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        **extra,
    )
    return (completion.choices[0].message.content or "").strip()


def _openai_compatible_chat(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages,
    temperature: float,
    max_tokens: int,
    extra_headers: dict | None = None,
) -> str:
    """Call any OpenAI-compatible /chat/completions endpoint (OpenRouter, Cerebras)."""
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    response = requests.post(
        base_url.rstrip("/") + "/chat/completions",
        headers=headers,
        json={
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
        timeout=40,
    )
    response.raise_for_status()
    payload = response.json()
    choices = payload.get("choices") or []
    if not choices:
        raise RuntimeError("provider returned no choices.")
    text = ((choices[0].get("message") or {}).get("content") or "").strip()
    if not text:
        raise RuntimeError("provider returned an empty response.")
    return text


def _openrouter_chat(messages, temperature: float, max_tokens: int, model: str | None) -> str:
    api_key = _env_key("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set.")
    model = model or os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct")
    return _openai_compatible_chat(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        # Optional attribution headers OpenRouter recommends; harmless if unset.
        extra_headers={
            "HTTP-Referer": os.getenv("OPENROUTER_REFERER", "https://bullseye.help"),
            "X-Title": os.getenv("OPENROUTER_TITLE", "Bullseye"),
        },
    )


def _cerebras_chat(messages, temperature: float, max_tokens: int, model: str | None) -> str:
    api_key = _env_key("CEREBRAS_API_KEY")
    if not api_key:
        raise RuntimeError("CEREBRAS_API_KEY is not set.")
    model = model or os.getenv("CEREBRAS_MODEL", "llama-3.3-70b")
    return _openai_compatible_chat(
        base_url="https://api.cerebras.ai/v1",
        api_key=api_key,
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )


# gemini-2.0-flash (the old default) is being retired. The "-latest" alias
# follows Google's current Flash model; GEMINI_MODEL overrides both.
GEMINI_MODEL_FALLBACKS = ("gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash")


def _gemini_chat(messages, temperature: float, max_tokens: int) -> str:
    api_key = _env_key("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")
    configured = (os.getenv("GEMINI_MODEL") or "").strip()
    models = [configured] if configured else []
    models += [m for m in GEMINI_MODEL_FALLBACKS if m != configured]

    system_chunks: list[str] = []
    contents: list[dict] = []
    for message in messages:
        role = message.get("role")
        text = message.get("content") or ""
        if role == "system":
            system_chunks.append(text)
            continue
        contents.append(
            {
                "role": "model" if role == "assistant" else "user",
                "parts": [{"text": text}],
            }
        )

    body: dict = {
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            # Current Flash models think before answering and those tokens
            # count against this limit; leave room so replies aren't cut off.
            "maxOutputTokens": max_tokens + 1024,
        },
    }
    if system_chunks:
        body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_chunks)}]}

    last_error: Exception | None = None
    for model in models:
        response = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            # Key in a header, not the query string, so it never lands in URL logs.
            headers={"x-goog-api-key": api_key},
            json=body,
            timeout=30,
        )
        if response.status_code in (404, 429, 500, 503):
            last_error = RuntimeError(f"Gemini {model}: HTTP {response.status_code}")
            print(f"[LLM] gemini {model} unavailable ({response.status_code}), trying next Gemini model")
            continue
        response.raise_for_status()
        payload = response.json()
        candidates = payload.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini returned no candidates.")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts if not part.get("thought")).strip()
        if not text:
            raise RuntimeError("Gemini returned an empty response.")
        return text
    raise last_error or RuntimeError("No Gemini model available.")


def _call_provider(provider: str, messages, temperature: float, max_tokens: int, model: str | None) -> str:
    if provider == "groq":
        return _groq_chat(messages, temperature, max_tokens, model)
    if provider == "gemini":
        return _gemini_chat(messages, temperature, max_tokens)
    if provider == "openrouter":
        return _openrouter_chat(messages, temperature, max_tokens, model)
    if provider == "cerebras":
        return _cerebras_chat(messages, temperature, max_tokens, model)
    raise RuntimeError(f"unknown provider: {provider}")


_EM_DASH = re.compile(r"[ \t]*—[ \t]*")
_SPACED_EN_DASH = re.compile(r"[ \t]+–[ \t]+")
# "**Industry norms** — some sectors ..." at the start of a line introduces the term.
_TERM_DASH = re.compile(r"^([ \t]*(?:[-*•][ \t]+|\d+[.)][ \t]+)?\*\*[^*\n]+\*\*)[ \t]*[—–][ \t]*", re.MULTILINE)


# Signs that say in one character what a reader should not have to decode.
_SIGNS = (("≈", "about"), ("≥", "at least"), ("≤", "at most"))


_FORMULA = re.compile(r"\\\[(.*?)\\\]|\$\$(.*?)\$\$|\\\((.*?)\\\)|\$([^$\n]*\\[a-zA-Z][^$\n]*)\$", re.DOTALL)
_FRACTION = re.compile(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_MATHS = {"times": "×", "cdot": "×", "div": "÷", "approx": "≈", "geq": "≥", "ge": "≥", "leq": "≤", "le": "≤", "pm": "±", "sum": "sum of", "rightarrow": "→", "to": "→"}


def _in_plain_maths(found: re.Match) -> str:
    text, before = next(part for part in found.groups() if part is not None), None
    side = lambda part: f"({part.strip()})" if re.search(r"\s[-+−–×÷]\s", part.strip()) else part.strip()  # noqa: E731
    while text != before:
        before = text
        text = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname)\s*\{([^{}]*)\}", r"\1", text)
        text = _FRACTION.sub(lambda m: f"{side(m[1])} ÷ {side(m[2])}", text)
        text = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"√(\1)", text)
    text = re.sub(r"\\([%$#&_{}])", r"\1", re.sub(r"\\(?:left|right|displaystyle|[,;:! ]|quad|qquad)", " ", text))
    text = re.sub(r"\\([a-zA-Z]+)", lambda m: f" {_MATHS.get(m[1], m[1])} ", text)
    return re.sub(r"\s+", " ", re.sub(r"[_^]\{([^{}]*)\}", r" \1", text)).strip()


def plain_dashes(text: str) -> str:
    """Swap the em dashes, signs and formulas models love for plain words in user-facing prose.

    A spaced or unspaced em dash becomes ", ", and so does a spaced en dash used
    as a dash. Number ranges written with an unspaced en dash are left alone.
    """
    if not text:
        return text
    # Hyphens and spaces that never break leave ragged lines on a phone, and the thin ones hardly show.
    text = re.sub(r"[\u00a0\u2000-\u200a\u202f\u205f]", " ", re.sub(r"[\u200b\u2060\ufeff]", "", text)).replace("\u2011", "-")
    text = _FORMULA.sub(_in_plain_maths, text)
    text = re.sub(r"(?<=\|)[ \t]*[—–-][ \t]*(?=\|)", "  ", text)  # An empty cell of a table.
    text = _TERM_DASH.sub(r"\1: ", text)
    text = _EM_DASH.sub(", ", text)
    text = _SPACED_EN_DASH.sub(", ", text)
    text = re.sub(r",\s*,", ",", text)
    text = re.sub(r",\s*([.!?:;)])", r"\1", text)
    text = re.sub(r"(^|\n), ", r"\1", text)
    for sign, words in _SIGNS:
        text = re.sub(rf"(^|[(\[\n])?[ \t]*{sign}[ \t]*", lambda m: f"{m.group(1)}{words} " if m.group(1) is not None else f" {words} ", text)
    text = re.sub(r"\babout about\b", "about", re.sub(r"(?<![~\w])~(?=[₹$\d])", "about ", text))
    text = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", text)
    return re.sub(r"(\d) +%", r"\1%", text)


def chat(
    messages: list[dict],
    *,
    temperature: float = 0.3,
    max_tokens: int = 1200,
    model: str | None = None,
    prefer: str = "groq",
) -> dict:
    """Return {"text": str, "model": <provider>}.

    Tries the preferred provider first, then walks the rest of the chain,
    skipping any provider without a configured key. Raises RuntimeError only
    when every available provider fails.
    """
    order = [prefer] + [p for p in _PROVIDER_ORDER if p != prefer]
    # A per-call ``model`` override only makes sense for the preferred provider;
    # downstream fallbacks use their own configured default model.
    errors: list[str] = []
    attempted = False
    for index, provider in enumerate(order):
        if not _provider_available(provider):
            continue
        attempted = True
        provider_model = model if index == 0 else None
        try:
            text = _call_provider(provider, messages, temperature, max_tokens, provider_model)
            return {"text": text, "model": provider}
        except Exception as exc:  # noqa: BLE001 - we want to try the next provider
            errors.append(f"{provider}: {exc}")
            print(f"[LLM] {provider} failed, trying next provider: {exc}")
            continue
    if not attempted:
        raise RuntimeError("No LLM provider configured. Set GROQ_API_KEY (and ideally a fallback key).")
    raise RuntimeError("All LLM providers failed. " + " | ".join(errors))


def numbers_not_in(answer: str, facts: str) -> list[str]:
    """The numbers of an answer that the facts do not hold, not even rounded. "200-day" and "6 months" are no numbers."""
    known = [float(number) for number in re.findall(r"\d+(?:\.\d+)?", facts.replace(",", ""))]
    said = re.sub(r"\b\d+[\s-]*(?:day|session|week|month|year)s?\b", " ", answer.replace(",", ""), flags=re.IGNORECASE)
    made_up = [
        number
        for number in re.findall(r"\d+(?:\.\d+)?", said)
        if not any(abs(one - float(number)) <= 0.51 * 10 ** -len(number.partition(".")[2]) for one in known)
    ]
    # Spelled out, a number cannot be checked, and nobody reads it with pleasure.
    return made_up + re.findall(r"\b(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)(?:-\w+)?\b(?= (?:per ?cent|point|of|trades))", answer.lower())


_NUMBER = r"(-?\d+(?:\.\d+)?)"
_STAY = r"(?:(?!,|[.!?]\s| and | but | while | though | although |higher|lower)[^;\d])"  # Within what is said of one figure.
_BESIDE = re.compile(
    rf"\b(?:(?P<more>higher)|lower)\b{_STAY}{{0,60}}?{_NUMBER}{_STAY}{{0,40}}?\b(?:versus|vs\.?|compared (?:with|to)|against|than)(?!\w){_STAY}{{0,60}}?{_NUMBER}|"
    rf"{_NUMBER}[^;,\d]{{0,12}}\bis (?:much |far |slightly )?(?:(?P<above>higher)|lower) than{_STAY}{{0,60}}?{_NUMBER}",
    re.IGNORECASE,
)


def wrong_way_round(answer: str) -> list[str]:
    """What an answer calls lower though it is higher: "a lower price-to-book of 2.28 compared with 2.15"."""
    wrong = []
    for found in _BESIDE.finditer(answer.replace(",", "") if re.search(r"\d,\d", answer) else answer):
        first, second = (float(number) for number in ((found[2], found[3]) if found[2] else (found[4], found[6])))
        more = bool(found["more"] or found["above"])
        if (first < second) if more else (first > second):
            wrong.append(f"{first:g} is not {'higher' if more else 'lower'} than {second:g}")
    return wrong


def chat_with_facts(messages: list[dict], facts: str, mixed_up: Callable[[str], list[str]] | None = None, **options) -> dict | None:
    """chat() for an answer that may use only given numbers. `mixed_up` finds those that are said of something else.
    The model is told once what is wrong; None means that it did it again."""
    wrong: list[str] = []
    for _ in range(2):
        result = chat(messages, **options)
        wrong = numbers_not_in(result["text"], facts) or [*wrong_way_round(result["text"]), *(mixed_up(result["text"]) if mixed_up else [])]
        if not wrong:
            return result
        again = f"This does not fit what you were given: {', '.join(wrong)}. Write the answer again with only the numbers you have, in digits, and each for what it is."
        messages = [*messages, {"role": "assistant", "content": result["text"]}, {"role": "user", "content": again}]
    print(f"[LLM] an answer was put in fixed words: the model got {wrong} wrong twice")
    return None


def any_provider_available() -> bool:
    return any(_provider_available(p) for p in _PROVIDER_ORDER)


def configured_providers() -> list[str]:
    """List providers that currently have a usable key (for diagnostics/logging)."""
    return [p for p in _PROVIDER_ORDER if _provider_available(p)]
