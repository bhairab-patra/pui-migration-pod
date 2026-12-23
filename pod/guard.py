"""Guard rails. Three jobs: keep secrets out of anything sent to an AI service or written to a log, keep sensitive and
generated files out of what the pod writes, and warn (or refuse, for AI output) when a change adds risky code."""
import fnmatch
import re
from pathlib import PurePosixPath

# Files whose contents are never sent to an AI service and never written back into your folder by the pod.
SENSITIVE = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.keystore", "*.jks", "id_rsa*", "id_ed25519*",
             "credentials", "credentials.*", "secrets.*", "*.secret", ".npmrc", ".netrc", "*.tfvars", "*.tfstate")
# Folders the pod never writes into.
PROTECTED_DIRS = {".git", "node_modules", ".angular", ".pod-dist", ".ssh", ".aws"}

_SECRETS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"), "private key"),
    (re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[A-Z0-9]{16}\b"), "AWS access key id"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), "Anthropic key"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"), "GitHub token"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{30,}"), "npm token"),
    (re.compile(r"\bgl[a-z]{2,6}-[A-Za-z0-9_\-.]{16,}"), "GitLab token"),
    (re.compile(r"(?<=:_authToken=)(?!\$\{|<|\[|YOUR_)[^\s'\"]{8,}"), "npm token"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "JWT"),
    (re.compile(r"(?i)\b(aws_secret_access_key|aws_session_token)\b\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{16,}"), "AWS secret"),
    (re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\b"
                r"(\s*[:=]\s*)(['\"])[^'\"\s]{8,}\3"), "credential"),
]


def sensitive_path(path: str) -> bool:
    """True for files that must not be sent to an AI service or written by the pod."""
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if any(part in PROTECTED_DIRS for part in parts[:-1]):
        return True
    name = parts[-1].lower() if parts else ""
    return any(fnmatch.fnmatch(name, pattern) for pattern in SENSITIVE)


def redact(text: str) -> tuple[str, int]:
    """Replace anything that looks like a secret. Returns the text and how many were replaced."""
    count = 0

    def mask(label):
        def repl(match):
            nonlocal count
            count += 1
            if label == "credential":  # keep the name and quotes, hide the value
                return f"{match.group(1)}{match.group(2)}{match.group(3)}[hidden by the pod]{match.group(3)}"
            return f"[{label} hidden by the pod]"
        return repl

    for pattern, label in _SECRETS:
        text = pattern.sub(mask(label), text)
    return text, count


# Code an AI answer may never newly introduce. A person can still write it by hand; the pod will not.
_FORBIDDEN = [
    (re.compile(r"\beval\s*\("), "eval()"),
    (re.compile(r"\bnew\s+Function\s*\("), "new Function()"),
    (re.compile(r"child_process|\brequire\(\s*['\"]fs['\"]\s*\)"), "Node process or file access"),
    (re.compile(r"\bbypassSecurityTrust\w*"), "bypassSecurityTrust* (turns off Angular's XSS protection)"),
    (re.compile(r"document\.write\s*\("), "document.write()"),
    (re.compile(r"<script\b", re.I), "a <script> tag"),
    (re.compile(r"\binnerHTML\s*=|\bouterHTML\s*="), "innerHTML assignment"),
    (re.compile(r"\[innerHTML\]"), "[innerHTML] binding"),
]
# Worth a human look, never refused.
_WARN = _FORBIDDEN + [
    (re.compile(r"https?://(?!localhost|127\.0\.0\.1)[\w.-]+\.[a-z]{2,}", re.I), "a new external web address"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\.setItem\(\s*['\"][^'\"]*(?:token|secret|password)", re.I), "a token stored in the browser"),
    (re.compile(r"\bXMLHttpRequest\b|\bnavigator\.sendBeacon\b"), "a new network call"),
]


def forbidden_additions(old: str, new: str) -> list[str]:
    """What an AI rewrite introduces that the file did not already contain."""
    return [label for pattern, label in _FORBIDDEN if pattern.search(new) and not pattern.search(old)]


def risky_additions(diff: str) -> list[dict]:
    """Added lines of a diff that deserve a look before approval: [{file, what, line}]."""
    found, file = [], ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            file = line[4:].removeprefix("b/")
        elif line.startswith("+") and not line.startswith("+++"):
            for pattern, label in _WARN:
                if pattern.search(line):
                    found.append({"file": file, "what": label, "line": line[1:].strip()[:160]})
    seen, unique = set(), []
    for item in found:
        key = (item["file"], item["what"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique[:20]
