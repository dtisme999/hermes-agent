from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class SkillRuntimeTool:
    name: str
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    handler: Callable[[dict[str, Any]], Any] | None = None


@dataclass(frozen=True)
class SkillRuntimeToolResult:
    success: bool
    name: str
    output: Any = None
    error: str | None = None


@dataclass(frozen=True)
class SkillPromptResult:
    content: str
    requested_skills: list[str] = field(default_factory=list)
    loaded_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return not self.missing_skills


@dataclass(frozen=True)
class SkillRuntimeConfig:
    skills_dir: Path
    external_dirs: tuple[Path, ...] = ()
    disabled_skills: frozenset[str] = frozenset()
    default_skills: tuple[str, ...] = ()
    platform: str | None = None
    env: dict[str, str] | None = None
    session_id: str | None = None
    template_vars: bool = True
    inline_shell: bool = False
    inline_shell_timeout: int = 10
    script_timeout: int = 60
    output_limit: int = 120_000
    provider_credential_blocklist: frozenset[str] = frozenset()
    tools: dict[str, SkillRuntimeTool] = field(default_factory=dict)

    def roots(self) -> list[Path]:
        roots = [self.skills_dir]
        roots.extend(self.external_dirs)
        return roots


@dataclass(frozen=True)
class SkillMetadata:
    name: str
    description: str
    category: str | None
    skill_dir: Path
    skill_md: Path


@dataclass(frozen=True)
class SkillLoadResult:
    success: bool
    name: str | None = None
    content: str = ""
    description: str = ""
    path: str | None = None
    skill_dir: Path | None = None
    linked_files: dict[str, list[str]] | None = None
    frontmatter: dict[str, Any] = field(default_factory=dict)
    required_environment_variables: list[dict[str, Any]] = field(default_factory=list)
    missing_required_environment_variables: list[str] = field(default_factory=list)
    setup_needed: bool = False
    error: str | None = None


@dataclass(frozen=True)
class SkillRunResult:
    success: bool
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    command: list[str]
    cwd: str | None
