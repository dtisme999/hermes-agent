from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath


EXCLUDED_SKILL_DIRS = frozenset(
    {
        ".git",
        ".github",
        ".hub",
        ".archive",
        ".venv",
        "venv",
        "node_modules",
        "site-packages",
        "__pycache__",
        ".tox",
        ".nox",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)

SUPPORT_DIRS = frozenset({"references", "templates", "assets", "scripts"})


def has_traversal_component(path_str: str) -> bool:
    return ".." in Path(path_str).parts


def validate_relative_lookup(name: str) -> str | None:
    if not isinstance(name, str):
        return "Skill name must be a string."
    candidate = name.strip()
    if (
        PurePosixPath(candidate).is_absolute()
        or PureWindowsPath(candidate).is_absolute()
        or PureWindowsPath(candidate).drive
    ):
        return "Skill name must be a relative path within the skills directory."
    if has_traversal_component(candidate):
        return "Skill name cannot contain '..' path traversal components."
    return None


def validate_within_dir(path: Path, root: Path) -> str | None:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError) as exc:
        return f"Path escapes allowed directory: {exc}"
    return None


def is_skill_support_path(path: Path) -> bool:
    parts = path.parts
    for idx, part in enumerate(parts[:-1]):
        if part not in SUPPORT_DIRS or idx == 0:
            continue
        skill_root = Path(*parts[:idx])
        if (skill_root / "SKILL.md").exists():
            return True
    return False


def iter_skill_index_files(skills_dir: Path, filename: str):
    matches: list[Path] = []
    if not skills_dir.is_dir():
        return
    for root, dirs, files in os.walk(skills_dir, followlinks=True):
        has_skill_md = "SKILL.md" in files
        dirs[:] = [
            d
            for d in dirs
            if d not in EXCLUDED_SKILL_DIRS
            and not (has_skill_md and d in SUPPORT_DIRS)
        ]
        if filename in files:
            matches.append(Path(root) / filename)
    for path in sorted(matches, key=lambda p: str(p.relative_to(skills_dir))):
        yield path


def category_from_path(skill_md: Path, roots: list[Path]) -> str | None:
    for root in roots:
        try:
            rel = skill_md.relative_to(root)
        except ValueError:
            continue
        if len(rel.parts) >= 3:
            return rel.parts[0]
        return None
    return None


def collect_linked_files(skill_dir: Path) -> dict[str, list[str]]:
    linked: dict[str, list[str]] = {}
    patterns = {
        "references": ["*.md"],
        "templates": ["*.md", "*.py", "*.yaml", "*.yml", "*.json", "*.tex", "*.sh"],
        "assets": ["*"],
        "scripts": ["*.py", "*.sh", "*.bash", "*.js", "*.mjs", "*.ts", "*.rb"],
    }
    for dirname, globs in patterns.items():
        base = skill_dir / dirname
        if not base.exists():
            continue
        items: list[str] = []
        for glob in globs:
            iterator = base.rglob(glob) if dirname in {"templates", "assets"} else base.glob(glob)
            for path in iterator:
                if path.is_file() and not path.is_symlink():
                    items.append(str(path.relative_to(skill_dir)))
        if items:
            linked[dirname] = sorted(set(items))
    return linked
