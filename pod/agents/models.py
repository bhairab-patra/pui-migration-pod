"""What each Claude model accepts, so changing the model in .env never breaks a migration.

Models differ in the request they take: newer ones think adaptively and take an effort level, older ones want a thinking
budget and reject the effort level, only some can hand a declined request to another model. A request in the wrong shape
is refused with a 400. Here the shape follows from the model's name; for a name that is not known (a company gateway, a
Bedrock inference profile, a model released later) the current shape is tried, and when the service says a setting is not
supported that setting is left out and the request is sent again. A refused request costs nothing.
"""
import os
import re

BUDGET = {"low": 2000, "medium": 6000, "high": 12000}  # thinking tokens for models that take a budget, not an effort level

# USD per million tokens: input, output, cache read. Claude API list prices, November 2026. Amazon Bedrock and company
# contracts have their own prices, so there nothing is shown unless POD_AI_PRICES says what you pay.
PRICES = {("fable", 5, 2): (8, 40, 0.2), ("fable", 5, 1): (10, 50, 0.25), ("opus", 5, 5): (4, 20, 0.2), ("opus", 5, 0): (5, 25, 0.5),
          ("opus", 4, 8): (5, 25, 0.5), ("opus", 4, 7): (5, 25, 0.5), ("opus", 4, 6): (5, 25, 0.5), ("sonnet", 5, 5): (2, 10, 0.1),
          ("sonnet", 5, 0): (2, 10, 0.2), ("sonnet", 4, 6): (3, 15, 0.3), ("haiku", 4, 5): (1, 5, 0.1)}

_learned: dict[str, dict] = {}  # model -> what the service has refused since the pod started


def family(model: str) -> tuple[str, int, int] | None:
    """'global.anthropic.claude-sonnet-4-6', 'claude-opus-4-1-20250805-v1:0', 'claude-3-5-sonnet-20241022' -> (name, major, minor)"""
    if m := re.search(r"claude-(\d)(?:-(\d))?-([a-z]+)", model):
        return m[3], int(m[1]), int(m[2] or 0)
    if m := re.search(r"claude-([a-z]+)-(\d{1,2})(?!\d)(?:-(\d{1,2})(?!\d))?", model):
        return m[1], int(m[2]), int(m[3] or 0)
    return None


def features(model: str, provider: str) -> dict:
    """thinking: adaptive | budget | none; effort, fallback, structured: may the request carry it?"""
    known = family(model)
    name, version = (known[0], known[1:]) if known else ("", (99, 0))
    found = {
        "thinking": "adaptive" if version >= (4, 6) else "budget" if version >= (3, 7) else "none",
        "effort": version >= (4, 6) or (name, *version) == ("opus", 4, 5),
        # Another model takes over when this one declines: only on the Claude API, and only for these.
        "fallback": provider == "anthropic" and version >= {"opus": (5, 0), "sonnet": (5, 5), "fable": (5, 1)}.get(name, (100, 0)),
        "structured": provider == "anthropic" and version >= (4, 5),
    }
    return {**found, **_learned.get(model, {})}


def learn(model: str, provider: str, error: Exception) -> str | None:
    """The service refused the request: which setting does it not know? Returns it, or None when that is not the problem."""
    if getattr(error, "status_code", None) != 400:
        return None
    text, now = str(error).lower(), features(model, provider)
    if now["fallback"] and "fallback" in text:
        change = {"fallback": False}
    elif now["structured"] and re.search(r"output_format|output_config\.format|json_schema|structured output", text):
        change = {"structured": False}
    elif now["effort"] and re.search(r"effort|output_config", text):
        change = {"effort": False}
    elif now["thinking"] != "none" and re.search(r"thinking|budget_tokens", text):
        change = {"thinking": "budget" if now["thinking"] == "adaptive" and family(model) is None else "none"}
    else:
        return None
    _learned.setdefault(model, {}).update(change)
    return next(iter(change))


def settings(model: str, provider: str, effort: str, max_tokens: int) -> dict:
    """The part of the request that depends on the model."""
    can, out = features(model, provider), {}
    if can["thinking"] == "adaptive":
        out["thinking"] = {"type": "adaptive"}
    elif can["thinking"] == "budget":
        out["thinking"] = {"type": "enabled", "budget_tokens": min(BUDGET.get(effort, 6000), max_tokens // 2)}
    if can["effort"]:  # always said, because the level a model uses by itself differs from model to model
        out["output_config"] = {"effort": effort}
    return out


def sdk_problem(model: str, provider: str) -> str | None:
    """Amazon Bedrock serves models before 4.7 only through the API version that the 1.x SDK speaks."""
    known = family(model)
    if provider != "bedrock" or not known or known[1:] >= (4, 7):
        return None
    try:
        from importlib.metadata import version
        installed = version("anthropic")
    except Exception:
        return None
    if int(installed.split(".")[0]) < 2:
        return None
    return (f"{model} on Amazon Bedrock needs the anthropic package below version 2 (installed: {installed}). "
            "Run: pip install -r requirements.txt")


def tokens(usage) -> dict:
    get = lambda name: int(getattr(usage, name, 0) or 0)
    return {"input": get("input_tokens"), "output": get("output_tokens"), "cached": get("cache_read_input_tokens"),
            "written": get("cache_creation_input_tokens")}


def _own_prices() -> dict[str, tuple]:
    """POD_AI_PRICES=claude-sonnet-4-6:3/15,claude-opus-5-5:4/20 (USD per million tokens, input/output)"""
    found = {}
    for part in os.environ.get("POD_AI_PRICES", "").split(","):
        if m := re.fullmatch(r"\s*(\S+?):([\d.]+)/([\d.]+)\s*", part):
            found[m[1]] = (float(m[2]), float(m[3]), float(m[2]) / 10)
    return found


def cost(provider: str, model: str, used: dict) -> float | None:
    """An estimate in USD, or None when the price is not known."""
    price = next((p for name, p in _own_prices().items() if name in model), None)
    if not price and provider == "anthropic":
        price = PRICES.get(family(model))
    if not price:
        return None
    return round((used["input"] * price[0] + used["written"] * price[0] * 1.25 + used["cached"] * price[2]
                  + used["output"] * price[1]) / 1_000_000, 4)
