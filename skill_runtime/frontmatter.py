from __future__ import annotations

import re
import sys
from typing import Any

import yaml


PLATFORM_MAP = {
    "macos": "darwin",
    "linux": "linux",
    "windows": "win32",
}


def parse_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    if not content.startswith("---"):
        return {}, content

    end_match = re.search(r"\n---\s*\n", content[3:])
    if not end_match:
        return {}, content

    yaml_content = content[3 : end_match.start() + 3]
    body = content[end_match.end() + 3 :]
    try:
        loader = getattr(yaml, "CSafeLoader", None) or yaml.SafeLoader
        parsed = yaml.load(yaml_content, Loader=loader)
        return (parsed if isinstance(parsed, dict) else {}), body
    except Exception:
        frontmatter: dict[str, Any] = {}
        for line in yaml_content.strip().splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            if key.strip():
                frontmatter[key.strip()] = value.strip()
        return frontmatter, body


def parse_tags(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    raw = str(value).strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    return [item.strip().strip("\"'") for item in raw.split(",") if item.strip()]


def skill_matches_platform(frontmatter: dict[str, Any], platform: str | None = None) -> bool:
    platforms = frontmatter.get("platforms")
    if not platforms:
        return True
    if not isinstance(platforms, list):
        platforms = [platforms]
    current = platform or sys.platform
    for item in platforms:
        normalized = str(item).lower().strip()
        mapped = PLATFORM_MAP.get(normalized, normalized)
        if current.startswith(mapped):
            return True
    return False


def skill_matches_environment(frontmatter: dict[str, Any], active_environments: set[str] | None = None) -> bool:
    environments = frontmatter.get("environments")
    if not environments:
        return True
    if not isinstance(environments, list):
        environments = [environments]
    active = active_environments
    if active is None:
        return True
    for item in environments:
        normalized = str(item).lower().strip()
        if normalized in active:
            return True
        if normalized not in {"kanban", "docker", "s6"}:
            return True
    return False


def extract_description(frontmatter: dict[str, Any], body: str = "", limit: int = 1024) -> str:
    desc = str(frontmatter.get("description") or "").strip().strip("'\"")
    if not desc:
        for line in body.strip().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                desc = line
                break
    if len(desc) > limit:
        return desc[: limit - 3] + "..."
    return desc


def required_environment_variables(frontmatter: dict[str, Any]) -> list[dict[str, Any]]:
    raw = frontmatter.get("required_environment_variables")
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raw = []

    prereqs = frontmatter.get("prerequisites")
    legacy = []
    if isinstance(prereqs, dict):
        env_vars = prereqs.get("env_vars")
        if isinstance(env_vars, str):
            legacy = [env_vars]
        elif isinstance(env_vars, list):
            legacy = [str(item) for item in env_vars if str(item).strip()]

    result: list[dict[str, Any]] = []
    seen: set[str] = set()

    def append(entry: dict[str, Any]) -> None:
        name = str(entry.get("name") or entry.get("env_var") or "").strip()
        if not name or name in seen:
            return
        normalized = {
            "name": name,
            "prompt": str(entry.get("prompt") or f"Enter value for {name}").strip(),
        }
        if entry.get("help"):
            normalized["help"] = str(entry["help"]).strip()
        if entry.get("required_for"):
            normalized["required_for"] = str(entry["required_for"]).strip()
        if entry.get("optional"):
            normalized["optional"] = True
        seen.add(name)
        result.append(normalized)

    for item in raw:
        if isinstance(item, str):
            append({"name": item})
        elif isinstance(item, dict):
            append(item)
    for name in legacy:
        append({"name": name})
    return result
