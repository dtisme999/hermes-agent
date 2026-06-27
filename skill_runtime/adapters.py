from __future__ import annotations

import os
import sys
from pathlib import Path

from .models import SkillRuntimeConfig
from .runtime import SkillRuntime


def build_hermes_skill_runtime(
    *,
    skills_dir: Path,
    task_id: str | None = None,
) -> SkillRuntime:
    """Create a SkillRuntime backed by the active Hermes process state."""
    try:
        from agent.skill_utils import get_disabled_skill_names, get_external_skills_dirs

        external_dirs = tuple(get_external_skills_dirs())
        disabled = frozenset(get_disabled_skill_names())
    except Exception:
        external_dirs = ()
        disabled = frozenset()

    try:
        from hermes_cli.config import load_config

        config = load_config() or {}
        skills_cfg = config.get("skills") if isinstance(config.get("skills"), dict) else {}
    except Exception:
        skills_cfg = {}

    try:
        from tools.environments.local import _HERMES_PROVIDER_ENV_BLOCKLIST

        provider_blocklist = frozenset(_HERMES_PROVIDER_ENV_BLOCKLIST)
    except Exception:
        provider_blocklist = frozenset()

    default_skills = _coerce_skills_config(
        skills_cfg.get("default_skills")
        or skills_cfg.get("preload")
        or skills_cfg.get("default")
    )

    return SkillRuntime(
        SkillRuntimeConfig(
            skills_dir=skills_dir,
            external_dirs=external_dirs,
            disabled_skills=disabled,
            default_skills=default_skills,
            platform=sys.platform,
            env=os.environ.copy(),
            session_id=task_id,
            template_vars=bool(skills_cfg.get("template_vars", True)),
            inline_shell=bool(skills_cfg.get("inline_shell", False)),
            inline_shell_timeout=int(skills_cfg.get("inline_shell_timeout", 10) or 10),
            provider_credential_blocklist=provider_blocklist,
        )
    )


def _coerce_skills_config(value) -> tuple[str, ...]:
    if not value:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
