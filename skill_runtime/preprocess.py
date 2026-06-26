from __future__ import annotations

import re
import subprocess
from pathlib import Path


_SKILL_TEMPLATE_RE = re.compile(r"\$\{(HERMES_SKILL_DIR|HERMES_SESSION_ID)\}")
_INLINE_SHELL_RE = re.compile(r"!`([^`\n]+)`")
_INLINE_SHELL_MAX_OUTPUT = 4000


def substitute_template_vars(content: str, skill_dir: Path | None, session_id: str | None) -> str:
    if not content:
        return content
    skill_dir_str = str(skill_dir) if skill_dir else None

    def replace(match: re.Match) -> str:
        token = match.group(1)
        if token == "HERMES_SKILL_DIR" and skill_dir_str:
            return skill_dir_str
        if token == "HERMES_SESSION_ID" and session_id:
            return session_id
        return match.group(0)

    return _SKILL_TEMPLATE_RE.sub(replace, content)


def run_inline_shell(command: str, cwd: Path | None, timeout: int) -> str:
    try:
        completed = subprocess.run(
            ["bash", "-c", command],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=max(1, int(timeout)),
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return f"[inline-shell timeout after {timeout}s: {command}]"
    except FileNotFoundError:
        return "[inline-shell error: bash not found]"
    except Exception as exc:
        return f"[inline-shell error: {exc}]"
    output = (completed.stdout or "").rstrip("\n")
    if not output and completed.stderr:
        output = completed.stderr.rstrip("\n")
    if len(output) > _INLINE_SHELL_MAX_OUTPUT:
        return output[:_INLINE_SHELL_MAX_OUTPUT] + "...[truncated]"
    return output


def expand_inline_shell(content: str, skill_dir: Path | None, timeout: int) -> str:
    if "!`" not in content:
        return content

    def replace(match: re.Match) -> str:
        command = match.group(1).strip()
        return run_inline_shell(command, skill_dir, timeout) if command else ""

    return _INLINE_SHELL_RE.sub(replace, content)


def preprocess_skill_content(
    content: str,
    skill_dir: Path | None,
    session_id: str | None,
    *,
    template_vars: bool = True,
    inline_shell: bool = False,
    inline_shell_timeout: int = 10,
) -> str:
    if template_vars:
        content = substitute_template_vars(content, skill_dir, session_id)
    if inline_shell:
        content = expand_inline_shell(content, skill_dir, inline_shell_timeout)
    return content
