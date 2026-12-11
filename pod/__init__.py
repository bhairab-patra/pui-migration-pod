"""Platform UI Library Pod, phase 1."""
import os
from pathlib import Path

# Settings for the AI agent can live in .env beside this package. Only these names are read,
# and a value already set in the terminal wins.
_ALLOWED = ("LLM_PROVIDER", "ANTHROPIC_MODEL", "ANTHROPIC_API_KEY", "AWS_REGION", "AWS_PROFILE",
            "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
_env = Path(__file__).resolve().parent.parent / ".env"
if _env.is_file() and not os.environ.get("POD_HOME"):
    for _line in _env.read_text(encoding="utf-8-sig").splitlines():
        _name, _, _value = _line.partition("=")
        if _name.strip() in _ALLOWED and _value.strip():
            os.environ.setdefault(_name.strip(), _value.strip().strip('"'))

# Run state holds repo paths and code locations, so never send traces to LangSmith unless asked.
if os.environ.get("POD_TRACING") != "1":
    os.environ["LANGSMITH_TRACING"] = os.environ["LANGSMITH_TRACING_V2"] = "false"
    os.environ["LANGCHAIN_TRACING"] = os.environ["LANGCHAIN_TRACING_V2"] = "false"
