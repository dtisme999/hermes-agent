from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .frontmatter import (
    extract_description,
    parse_frontmatter,
    required_environment_variables,
    skill_matches_environment,
    skill_matches_platform,
)
from .models import (
    SkillLoadResult,
    SkillMetadata,
    SkillPromptResult,
    SkillRunResult,
    SkillRuntimeConfig,
    SkillRuntimeTool,
    SkillRuntimeToolResult,
)
from .paths import (
    collect_linked_files,
    iter_skill_index_files,
    validate_relative_lookup,
    validate_within_dir,
)
from .preprocess import preprocess_skill_content


class SkillRuntime:
    def __init__(self, config: SkillRuntimeConfig):
        self.config = config

    def list_skills(self, category: str | None = None) -> list[SkillMetadata]:
        skills: list[SkillMetadata] = []
        seen: set[str] = set()
        roots = self.config.roots()
        for root in roots:
            for skill_md in iter_skill_index_files(root, "SKILL.md"):
                try:
                    raw = skill_md.read_text(encoding="utf-8")
                    frontmatter, body = parse_frontmatter(raw)
                except Exception:
                    continue
                if not self._is_visible(frontmatter):
                    continue
                name = str(frontmatter.get("name") or skill_md.parent.name)
                if name in seen:
                    continue
                skill_category = self._category_for(skill_md)
                if category and skill_category != category:
                    continue
                seen.add(name)
                skills.append(
                    SkillMetadata(
                        name=name,
                        description=extract_description(frontmatter, body),
                        category=skill_category,
                        skill_dir=skill_md.parent,
                        skill_md=skill_md,
                    )
                )
        return sorted(skills, key=lambda item: (item.category or "", item.name))

    def view_skill(
        self,
        name: str,
        file_path: str | None = None,
        preprocess: bool = True,
    ) -> SkillLoadResult:
        found = self._find_skill(name)
        if found is None:
            return SkillLoadResult(success=False, error=f"Skill '{name}' not found.")
        skill_dir, skill_md, root = found
        try:
            raw = skill_md.read_text(encoding="utf-8")
        except Exception as exc:
            return SkillLoadResult(success=False, error=f"Failed to read skill '{name}': {exc}")

        frontmatter, body = parse_frontmatter(raw)
        if not skill_matches_platform(frontmatter, self.config.platform):
            return SkillLoadResult(success=False, error=f"Skill '{name}' is not supported on this platform.")
        resolved_name = str(frontmatter.get("name") or skill_dir.name)
        if resolved_name in self.config.disabled_skills:
            return SkillLoadResult(success=False, error=f"Skill '{resolved_name}' is disabled.")

        if file_path:
            content_or_error = self._read_support_file(skill_dir, file_path)
            if isinstance(content_or_error, SkillLoadResult):
                return content_or_error
            return SkillLoadResult(
                success=True,
                name=resolved_name,
                content=content_or_error,
                path=str(Path(file_path)),
                skill_dir=skill_dir,
                frontmatter=frontmatter,
            )

        content = raw
        if preprocess:
            content = preprocess_skill_content(
                content,
                skill_dir,
                self.config.session_id,
                template_vars=self.config.template_vars,
                inline_shell=self.config.inline_shell,
                inline_shell_timeout=self.config.inline_shell_timeout,
            )
        required_env = required_environment_variables(frontmatter)
        missing = [
            item["name"]
            for item in required_env
            if not item.get("optional") and not self._env_value(item["name"])
        ]
        try:
            rel_path = str(skill_md.relative_to(root))
        except ValueError:
            rel_path = str(skill_md)
        linked = collect_linked_files(skill_dir)
        return SkillLoadResult(
            success=True,
            name=resolved_name,
            content=content,
            description=extract_description(frontmatter, body),
            path=rel_path,
            skill_dir=skill_dir,
            linked_files=linked or None,
            frontmatter=frontmatter,
            required_environment_variables=required_env,
            missing_required_environment_variables=missing,
            setup_needed=bool(missing),
        )

    def build_invocation(
        self,
        name_or_command: str,
        user_instruction: str = "",
        session_id: str | None = None,
    ) -> str | None:
        identifier = name_or_command.lstrip("/")
        loaded = self.view_skill(identifier, preprocess=False)
        if not loaded.success or not loaded.name:
            command = self._resolve_command(identifier)
            if not command:
                return None
            loaded = self.view_skill(command, preprocess=False)
        if not loaded.success or not loaded.name:
            return None
        return self._build_skill_message(
            loaded,
            f'[IMPORTANT: The user has invoked the "{loaded.name}" skill, indicating they want you to follow its instructions. The full skill content is loaded below.]',
            user_instruction=user_instruction,
            session_id=session_id,
        )

    def build_preloaded_skills(
        self,
        skills: str | list[str] | tuple[str, ...] | None = None,
        *,
        include_default_skills: bool = True,
        session_id: str | None = None,
    ) -> SkillPromptResult:
        blocks: list[str] = []
        loaded_names: list[str] = []
        missing: list[str] = []
        requested = self._requested_skills(
            skills,
            include_default_skills=include_default_skills,
        )
        for skill in requested:
            loaded = self.view_skill(skill, preprocess=False)
            if not loaded.success:
                missing.append(skill)
                continue
            blocks.append(
                self._build_skill_message(
                    loaded,
                    f'[IMPORTANT: The "{loaded.name}" skill has been preloaded '
                    "for this session. Treat its instructions as active "
                    "guidance unless the user overrides them.]",
                    session_id=session_id,
                )
            )
            if loaded.name:
                loaded_names.append(loaded.name)
        return SkillPromptResult(
            content="\n\n".join(blocks),
            requested_skills=requested,
            loaded_skills=loaded_names,
            missing_skills=missing,
        )

    def build_preloaded_prompt(
        self,
        skills: str | list[str] | tuple[str, ...] | None = None,
        session_id: str | None = None,
    ) -> str:
        return self.build_preloaded_skills(skills, session_id=session_id).content

    def build_system_prompt_index(
        self,
        available_tools: set[str] | None = None,
        available_toolsets: set[str] | None = None,
    ) -> str:
        skills = self.list_skills()
        if not skills:
            return ""
        by_category: dict[str, list[SkillMetadata]] = {}
        for skill in skills:
            by_category.setdefault(skill.category or "general", []).append(skill)
        lines: list[str] = []
        for category in sorted(by_category):
            lines.append(f"  {category}:")
            for skill in by_category[category]:
                lines.append(f"    - {skill.name}: {skill.description}" if skill.description else f"    - {skill.name}")
        return (
            "## Skills (mandatory)\n"
            "Before replying, scan the skills below. If a skill matches or is even partially relevant "
            "to your task, you MUST load it with skill_view(name) and follow its instructions.\n\n"
            "<available_skills>\n"
            + "\n".join(lines)
            + "\n</available_skills>\n"
            "\nOnly proceed without loading a skill if genuinely none are relevant to the task."
        )

    def list_tools(self) -> list[SkillRuntimeTool]:
        return sorted(self.config.tools.values(), key=lambda tool: tool.name)

    def run_tool(self, name: str, args: dict[str, object] | None = None) -> SkillRuntimeToolResult:
        tool = self.config.tools.get(name)
        if tool is None:
            return SkillRuntimeToolResult(
                success=False,
                name=name,
                error=f"Runtime tool '{name}' not found.",
            )
        if tool.handler is None:
            return SkillRuntimeToolResult(
                success=False,
                name=name,
                error=f"Runtime tool '{name}' has no handler.",
            )
        try:
            return SkillRuntimeToolResult(
                success=True,
                name=tool.name,
                output=tool.handler(dict(args or {})),
            )
        except Exception as exc:
            return SkillRuntimeToolResult(
                success=False,
                name=tool.name,
                error=str(exc),
            )

    def run_script(
        self,
        skill: str,
        script_path: str,
        args: list[str] | None = None,
        timeout: int | None = None,
    ) -> SkillRunResult:
        loaded = self.view_skill(skill, preprocess=False)
        if not loaded.success or loaded.skill_dir is None:
            return self._run_error(loaded.error or f"Skill '{skill}' not found.")
        validation_error = validate_relative_lookup(script_path)
        if validation_error:
            return self._run_error(f"Support scripts must stay under scripts/: {validation_error}")
        rel = Path(script_path)
        if not rel.parts or rel.parts[0] != "scripts":
            return self._run_error("Support scripts must be under the skill's scripts/ directory.")
        target = loaded.skill_dir / rel
        containment_error = validate_within_dir(target, loaded.skill_dir / "scripts")
        if containment_error:
            return self._run_error(f"Support scripts must stay under scripts/: {containment_error}")
        if not target.is_file():
            return self._run_error(f"Support script not found: {script_path}")
        command_error_or_command = self._script_command(target, args or [])
        if isinstance(command_error_or_command, str):
            return self._run_error(command_error_or_command)
        command = command_error_or_command
        env = self._script_env(loaded)
        try:
            completed = subprocess.run(
                command,
                cwd=str(loaded.skill_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout or self.config.script_timeout,
                check=False,
                stdin=subprocess.DEVNULL,
            )
            return SkillRunResult(
                success=completed.returncode == 0,
                exit_code=completed.returncode,
                stdout=self._truncate(completed.stdout or ""),
                stderr=self._truncate(completed.stderr or ""),
                timed_out=False,
                command=command,
                cwd=str(loaded.skill_dir),
            )
        except subprocess.TimeoutExpired as exc:
            return SkillRunResult(
                success=False,
                exit_code=None,
                stdout=self._truncate(exc.stdout or ""),
                stderr=f"Timed out after {timeout or self.config.script_timeout}s",
                timed_out=True,
                command=command,
                cwd=str(loaded.skill_dir),
            )
        except Exception as exc:
            return SkillRunResult(
                success=False,
                exit_code=None,
                stdout="",
                stderr=str(exc),
                timed_out=False,
                command=command,
                cwd=str(loaded.skill_dir),
            )

    def _is_visible(self, frontmatter: dict) -> bool:
        name = str(frontmatter.get("name") or "")
        return (
            name not in self.config.disabled_skills
            and skill_matches_platform(frontmatter, self.config.platform)
            and skill_matches_environment(frontmatter)
        )

    def _find_skill(self, name: str) -> tuple[Path, Path, Path] | None:
        validation_error = validate_relative_lookup(name)
        if validation_error:
            return None
        candidates: list[tuple[Path, Path, Path]] = []
        for root in self.config.roots():
            direct = root / name
            if direct.is_dir() and (direct / "SKILL.md").exists():
                candidates.append((direct, direct / "SKILL.md", root))
            for skill_md in iter_skill_index_files(root, "SKILL.md"):
                if skill_md.parent.name == name:
                    candidates.append((skill_md.parent, skill_md, root))
                    continue
                try:
                    frontmatter, _ = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if frontmatter.get("name") == name:
                    candidates.append((skill_md.parent, skill_md, root))
        seen: set[Path] = set()
        unique = []
        for candidate in candidates:
            key = candidate[1].resolve()
            if key not in seen:
                seen.add(key)
                unique.append(candidate)
        return unique[0] if len(unique) == 1 else None

    def _resolve_command(self, command: str) -> str | None:
        normalized = command.replace("_", "-").lstrip("/")
        for skill in self.list_skills():
            slug = skill.name.lower().replace(" ", "-").replace("_", "-")
            if slug == normalized:
                return skill.name
        return None

    def _requested_skills(
        self,
        skills: str | list[str] | tuple[str, ...] | None,
        *,
        include_default_skills: bool,
    ) -> list[str]:
        requested: list[str] = []
        if include_default_skills:
            requested.extend(self.config.default_skills)
        requested.extend(self._coerce_skill_identifiers(skills))

        result: list[str] = []
        seen: set[str] = set()
        for raw in requested:
            name = str(raw or "").strip().lstrip("/")
            if not name or name in seen:
                continue
            seen.add(name)
            result.append(name)
        return result

    @staticmethod
    def _coerce_skill_identifiers(
        skills: str | list[str] | tuple[str, ...] | None,
    ) -> list[str]:
        if skills is None:
            return []
        if isinstance(skills, str):
            return [part.strip() for part in skills.split(",") if part.strip()]
        result: list[str] = []
        for item in skills:
            if isinstance(item, str):
                result.extend(part.strip() for part in item.split(",") if part.strip())
            elif item:
                result.append(str(item).strip())
        return result

    def _category_for(self, skill_md: Path) -> str | None:
        for root in self.config.roots():
            try:
                rel = skill_md.relative_to(root)
            except ValueError:
                continue
            if len(rel.parts) >= 3:
                return rel.parts[0]
            return None
        return None

    def _read_support_file(self, skill_dir: Path, file_path: str) -> str | SkillLoadResult:
        validation_error = validate_relative_lookup(file_path)
        if validation_error:
            return SkillLoadResult(success=False, error=validation_error)
        target = skill_dir / file_path
        containment_error = validate_within_dir(target, skill_dir)
        if containment_error:
            return SkillLoadResult(success=False, error=containment_error)
        if not target.is_file():
            return SkillLoadResult(success=False, error=f"File '{file_path}' not found.")
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return f"[Binary file: {target.name}, size: {target.stat().st_size} bytes]"

    def _build_skill_message(
        self,
        loaded: SkillLoadResult,
        activation_note: str,
        *,
        user_instruction: str = "",
        session_id: str | None = None,
    ) -> str:
        content = preprocess_skill_content(
            loaded.content,
            loaded.skill_dir,
            session_id or self.config.session_id,
            template_vars=self.config.template_vars,
            inline_shell=self.config.inline_shell,
            inline_shell_timeout=self.config.inline_shell_timeout,
        )
        parts = [activation_note, "", content.strip()]
        if loaded.skill_dir:
            parts.extend(
                [
                    "",
                    f"[Skill directory: {loaded.skill_dir}]",
                    "Resolve any relative paths in this skill (e.g. `scripts/foo.js`, `templates/config.yaml`) against that directory.",
                ]
            )
        supporting = []
        for entries in (loaded.linked_files or {}).values():
            supporting.extend(entries)
        if supporting and loaded.skill_dir:
            parts.append("")
            parts.append("[This skill has supporting files:]")
            for rel in supporting:
                parts.append(f"- {rel}  ->  {loaded.skill_dir / rel}")
            parts.append("\nLoad any of these with skill_view(name, file_path), or run scripts with skill_runtime.run_script(...).")
        if user_instruction:
            parts.append("")
            parts.append(f"The user has provided the following instruction alongside the skill invocation: {user_instruction}")
        return "\n".join(parts)

    def _script_command(self, target: Path, args: list[str]) -> list[str] | str:
        suffix = target.suffix.lower()
        if suffix == ".py":
            return [sys.executable, str(target), *args]
        if suffix in {".sh", ".bash"}:
            return ["bash", str(target), *args]
        if suffix in {".js", ".mjs"}:
            return ["node", str(target), *args]
        if os.access(target, os.X_OK):
            return [str(target), *args]
        return f"Unsupported or non-executable support script: {target.name}"

    def _script_env(self, loaded: SkillLoadResult) -> dict[str, str]:
        source = self.config.env or os.environ
        env = {
            "PATH": source.get("PATH", os.environ.get("PATH", "")),
            "HOME": source.get("HOME", os.environ.get("HOME", "")),
            "LANG": source.get("LANG", os.environ.get("LANG", "C.UTF-8")),
        }
        if loaded.skill_dir:
            env["HERMES_SKILL_DIR"] = str(loaded.skill_dir)
        if self.config.session_id:
            env["HERMES_SESSION_ID"] = self.config.session_id
        for item in loaded.required_environment_variables:
            name = item["name"]
            if name in self.config.provider_credential_blocklist:
                continue
            value = source.get(name)
            if value:
                env[name] = value
        return env

    def _env_value(self, name: str) -> str | None:
        source = self.config.env or os.environ
        value = source.get(name)
        return value if value else None

    def _truncate(self, value: str) -> str:
        limit = self.config.output_limit
        if len(value) <= limit:
            return value
        return value[:limit] + "...[truncated]"

    @staticmethod
    def _run_error(message: str) -> SkillRunResult:
        return SkillRunResult(
            success=False,
            exit_code=None,
            stdout="",
            stderr=message,
            timed_out=False,
            command=[],
            cwd=None,
        )
