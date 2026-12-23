"""Platform UI Library Pod, phase 1."""
import os
import re
from pathlib import Path

# Settings for the AI agent can live in .env beside this package. Only these names and POD_... are read,
# and a value already set in the terminal wins.
_ALLOWED = ("LLM_PROVIDER", "ANTHROPIC_MODEL", "ANTHROPIC_API_KEY", "AWS_REGION", "AWS_PROFILE",
            "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")
_NEVER = ("POD_HOME", "POD_FAKE_BUILD")  # for the tests only
_env = Path(__file__).resolve().parent.parent / ".env"
if _env.is_file() and not os.environ.get("POD_HOME"):
    for _line in _env.read_text(encoding="utf-8-sig").splitlines():
        _name, _, _value = _line.partition("=")
        _name, _value = _name.strip(), re.sub(r"\s+#.*$", "", _value).strip().strip('"')  # `NAME=value   # a remark`
        if _value and (_name in _ALLOWED or (_name.startswith("POD_") and _name not in _NEVER)):
            os.environ.setdefault(_name, _value)

# Run state holds repo paths and code locations, so never send traces to LangSmith unless asked.
if os.environ.get("POD_TRACING") != "1":
    os.environ["LANGSMITH_TRACING"] = os.environ["LANGSMITH_TRACING_V2"] = "false"
    os.environ["LANGCHAIN_TRACING"] = os.environ["LANGCHAIN_TRACING_V2"] = "false"
