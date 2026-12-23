"""Every call to the AI model, on disk: what was asked, by which step, what came back, what it cost and how it ended.

  runs/<run>/ai/0001.json         the facts: step, purpose, model, effort, tokens, seconds, outcome, verdict
  runs/<run>/ai/0001.prompt.txt   exactly what was sent (secrets already hidden)
  runs/<run>/ai/0001.answer.txt   exactly what came back

`outcome` is what the pod did with the answer (applied, partly applied, nothing to change, refused, failed ...).
`verdict` is what the build, page and behaviour checks said afterwards. Together they show how well a prompt works, and
the totals per model show what changes when the model is changed. The files stay on this machine and go when the run is
deleted. POD_AI_TRACE=0 keeps the facts but not the texts. A problem in here never fails a migration step.
"""
import contextlib
import contextvars
import json
import os
import threading
import time

from .. import guard, shell, store
from . import models

PURPOSE: contextvars.ContextVar[str] = contextvars.ContextVar("pod_ai_purpose", default="Question")
STEP: contextvars.ContextVar[str | None] = contextvars.ContextVar("pod_ai_step", default=None)
_lock = threading.RLock()  # answers arrive in parallel
USED = ("applied", "partly applied")


@contextlib.contextmanager
def purpose(text: str):
    token = PURPOSE.set(text)
    try:
        yield
    finally:
        PURPOSE.reset(token)


def _folder(run_id: str):
    return store.RUNS / run_id / "ai"


def _run_id() -> str | None:
    return getattr(shell.CURRENT.get(), "run_id", None)


def _numbers(run_id: str) -> list[int]:
    folder = _folder(run_id)
    return sorted(int(p.stem) for p in folder.glob("*.json") if p.stem.isdigit()) if folder.is_dir() else []


def _change(call: str | None, **facts) -> None:
    if not call:
        return
    run_id, number = call.split("|")
    path = _folder(run_id) / f"{number}.json"
    with _lock, contextlib.suppress(OSError, ValueError):
        record = store.read_json(path)
        if record:
            store.write_json(path, {**record, **facts})


def _text(call: str | None, kind: str, text: str) -> None:
    if call and os.environ.get("POD_AI_TRACE", "1") != "0":
        run_id, number = call.split("|")
        with contextlib.suppress(OSError):
            (_folder(run_id) / f"{number}.{kind}.txt").write_text(guard.redact(text)[0], encoding="utf-8", newline="\n")


def begin(model: str, provider: str, effort: str, prompts: str, files: list[str], light: bool, prompt: str) -> str | None:
    """A call is about to be sent. Returns its name, or None when it does not belong to a run."""
    run_id = _run_id()
    if not run_id:
        return None
    try:
        with _lock:
            number = f"{(_numbers(run_id) or [0])[-1] + 1:04d}"
            store.write_json(_folder(run_id) / f"{number}.json", {
                "n": int(number), "at": store.now(), "started": time.time(), "step": STEP.get(), "purpose": PURPOSE.get(),
                "model": model, "provider": provider, "effort": effort, "light": light, "prompts": prompts, "files": files,
                "outcome": "waiting", "verdict": None})
    except OSError:
        return None
    call = f"{run_id}|{number}"
    _text(call, "prompt", prompt)
    return call


def end(call: str | None, outcome: str, usage=None, answer: str = "", reason: str = "", served: str | None = None) -> None:
    if not call:
        return
    run_id, number = call.split("|")
    record = store.read_json(_folder(run_id) / f"{number}.json") or {}
    facts = {"outcome": outcome, "seconds": round(time.time() - record.get("started", time.time()), 1)}
    if usage is not None:
        tokens = models.tokens(usage)
        facts.update(tokens=tokens, cost=models.cost(record.get("provider", ""), served or record.get("model", ""), tokens))
    if reason:
        facts["reason"] = guard.redact(reason)[0][:600]
    if served and served != record.get("model"):
        facts["servedBy"] = served  # the provider answered with another model than the one asked for
    _change(call, **facts)
    if answer:
        _text(call, "answer", answer)


def outcome(call: str | None, value: str, reason: str = "") -> None:
    """What the pod did with the answer. An answer prepared ahead belongs to a step from here on."""
    _change(call, outcome=value, **({"reason": guard.redact(reason)[0][:600]} if reason else {}),
            **({"step": STEP.get()} if STEP.get() else {}))


def verdict(run_id: str, step: str, ok: bool, why: str = "") -> None:
    """The checks have run: every answer this step has used since the last check gets the result."""
    with contextlib.suppress(OSError, ValueError):
        for record in calls(run_id):
            if record.get("step") == step and record.get("verdict") is None and record.get("outcome") in USED:
                _change(f"{run_id}|{record['n']:04d}", verdict="passed" if ok else "failed",
                        **({} if ok else {"why": guard.redact(why)[0][:600]}))


def calls(run_id: str) -> list[dict]:
    found = []
    for number in _numbers(run_id):
        with contextlib.suppress(OSError, ValueError):
            found.append(store.read_json(_folder(run_id) / f"{number:04d}.json"))
    return [c for c in found if c]


def text(run_id: str, number: int, kind: str) -> str | None:
    path = _folder(run_id) / f"{number:04d}.{kind}.txt"
    return path.read_text(encoding="utf-8", errors="replace") if kind in ("prompt", "answer") and path.is_file() else None


def summary(run_id: str) -> dict:
    """For the page: every call, and per model how many of its answers were used and passed the checks first time."""
    records, by_model = calls(run_id), {}
    for c in records:
        row = by_model.setdefault(c.get("model", ""), {"model": c.get("model", ""), "calls": 0, "used": 0, "passed": 0, "failed": 0,
                                                       "wasted": 0, "input": 0, "output": 0, "cached": 0, "seconds": 0, "cost": 0})
        tokens = c.get("tokens") or {}
        row["calls"] += 1
        row["used"] += c.get("outcome") in USED
        row["passed"] += c.get("verdict") == "passed"
        row["failed"] += c.get("verdict") == "failed"
        row["wasted"] += c.get("verdict") == "failed" or c.get("outcome") in ("failed", "refused", "unreadable", "cut off", "stopped")
        row["input"] += tokens.get("input", 0) + tokens.get("written", 0)
        row["output"] += tokens.get("output", 0)
        row["cached"] += tokens.get("cached", 0)
        row["seconds"] = round(row["seconds"] + (c.get("seconds") or 0), 1)
        if tokens:  # one call without a known price makes the total unknown: never show a sum that is too low
            row["cost"] = None if row["cost"] is None or c.get("cost") is None else round(row["cost"] + c["cost"], 4)
    return {"calls": records, "models": list(by_model.values())}


def dump(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, default=str)
