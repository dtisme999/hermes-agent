import os
import sys

from skill_runtime import SkillRuntime, SkillRuntimeConfig, SkillRuntimeTool


def _make_skill(root, name, frontmatter_extra="", body="Follow these steps."):
    skill_dir = root / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"""---
name: {name}
description: Description for {name}.
{frontmatter_extra}---

# {name}

{body}
""",
        encoding="utf-8",
    )
    return skill_dir


def test_runtime_lists_and_views_new_skill_from_startup_roots(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    skill_dir = _make_skill(skills_root, "fresh-skill", body="Use the fresh flow.")
    (skill_dir / "references").mkdir()
    (skill_dir / "references" / "guide.md").write_text("guide", encoding="utf-8")
    (skill_dir / "scripts").mkdir()
    (skill_dir / "scripts" / "check.py").write_text("print('ok')", encoding="utf-8")

    runtime = SkillRuntime(SkillRuntimeConfig(skills_dir=skills_root))

    listed = runtime.list_skills()
    assert [skill.name for skill in listed] == ["fresh-skill"]

    loaded = runtime.view_skill("fresh-skill")
    assert loaded.success is True
    assert loaded.name == "fresh-skill"
    assert "Use the fresh flow." in loaded.content
    assert loaded.skill_dir == skill_dir
    assert loaded.linked_files == {
        "references": ["references/guide.md"],
        "scripts": ["scripts/check.py"],
    }


def test_runtime_lists_nested_support_files(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    skill_dir = _make_skill(skills_root, "nested")
    (skill_dir / "references" / "layouts").mkdir(parents=True)
    (skill_dir / "references" / "layouts" / "bento.md").write_text(
        "bento layout",
        encoding="utf-8",
    )
    (skill_dir / "scripts" / "helpers").mkdir(parents=True)
    (skill_dir / "scripts" / "helpers" / "check.py").write_text(
        "print('ok')",
        encoding="utf-8",
    )

    runtime = SkillRuntime(SkillRuntimeConfig(skills_dir=skills_root))

    loaded = runtime.view_skill("nested")

    assert loaded.success is True
    assert loaded.linked_files == {
        "references": ["references/layouts/bento.md"],
        "scripts": ["scripts/helpers/check.py"],
    }


def test_runtime_builds_invocation_message_for_loaded_skill(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    _make_skill(skills_root, "fresh-skill", body="Use the fresh flow.")

    runtime = SkillRuntime(SkillRuntimeConfig(skills_dir=skills_root))

    message = runtime.build_invocation(
        "/fresh-skill",
        user_instruction="apply it now",
        session_id="sess-1",
    )

    assert message is not None
    assert 'invoked the "fresh-skill" skill' in message
    assert "Use the fresh flow." in message
    assert "apply it now" in message
    assert f"[Skill directory: {skills_root / 'fresh-skill'}]" in message


def test_runtime_builds_preloaded_prompt_from_default_skills(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    _make_skill(skills_root, "default-one", body="Default one instructions.")
    _make_skill(skills_root, "default-two", body="Default two instructions.")

    runtime = SkillRuntime(
        SkillRuntimeConfig(
            skills_dir=skills_root,
            default_skills=("default-one", "default-two"),
        )
    )

    result = runtime.build_preloaded_skills()

    assert result.success is True
    assert result.loaded_skills == ["default-one", "default-two"]
    assert result.missing_skills == []
    assert 'preloaded for this session' in result.content
    assert "Default one instructions." in result.content
    assert "Default two instructions." in result.content


def test_runtime_builds_preloaded_prompt_from_default_and_requested_skills(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    _make_skill(skills_root, "base", body="Base instructions.")
    _make_skill(skills_root, "extra", body="Extra instructions.")

    runtime = SkillRuntime(
        SkillRuntimeConfig(
            skills_dir=skills_root,
            default_skills=("base",),
        )
    )

    result = runtime.build_preloaded_skills(
        ["extra", "base", "missing"],
        session_id="sess-1",
    )

    assert result.success is False
    assert result.requested_skills == ["base", "extra", "missing"]
    assert result.loaded_skills == ["base", "extra"]
    assert result.missing_skills == ["missing"]
    assert result.content.count("Base instructions.") == 1
    assert "Extra instructions." in result.content


def test_runtime_runs_python_support_script_with_skill_environment(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    skill_dir = _make_skill(
        skills_root,
        "scripted",
        frontmatter_extra=(
            "required_environment_variables:\n"
            "  - name: SKILL_RUNTIME_TEST_TOKEN\n"
        ),
    )
    scripts_dir = skill_dir / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "echo_env.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "print(Path.cwd().name)\n"
        "print(Path(os.environ['HERMES_SKILL_DIR']).name)\n"
        "print(os.environ.get('HERMES_SESSION_ID'))\n"
        "print(os.environ.get('SKILL_RUNTIME_TEST_TOKEN'))\n",
        encoding="utf-8",
    )

    runtime = SkillRuntime(
        SkillRuntimeConfig(
            skills_dir=skills_root,
            env={"SKILL_RUNTIME_TEST_TOKEN": "present"},
            session_id="sess-1",
        )
    )

    result = runtime.run_script("scripted", "scripts/echo_env.py")

    assert result.success is True
    assert result.exit_code == 0
    assert result.stderr == ""
    assert result.stdout.splitlines() == ["scripted", "scripted", "sess-1", "present"]
    assert result.cwd == str(skill_dir)
    assert result.command[0] == sys.executable


def test_runtime_rejects_support_script_path_escape(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    _make_skill(skills_root, "scripted")

    runtime = SkillRuntime(SkillRuntimeConfig(skills_dir=skills_root))

    result = runtime.run_script("scripted", "../outside.py")

    assert result.success is False
    assert result.exit_code is None
    assert "scripts/" in result.stderr


def test_runtime_does_not_pass_undeclared_environment_variables(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILL_RUNTIME_SECRET", "host-secret")
    skills_root = tmp_path / "skills"
    skills_root.mkdir()
    skill_dir = _make_skill(skills_root, "scripted")
    scripts_dir = skill_dir / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "env.py").write_text(
        "import os\nprint(os.environ.get('SKILL_RUNTIME_SECRET', 'missing'))\n",
        encoding="utf-8",
    )

    runtime = SkillRuntime(
        SkillRuntimeConfig(
            skills_dir=skills_root,
            env=os.environ.copy(),
        )
    )

    result = runtime.run_script("scripted", "scripts/env.py")

    assert result.success is True
    assert result.stdout.strip() == "missing"


def test_runtime_runs_registered_host_tool(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()

    def uppercase(args):
        return {"value": args["text"].upper()}

    runtime = SkillRuntime(
        SkillRuntimeConfig(
            skills_dir=skills_root,
            tools={
                "uppercase": SkillRuntimeTool(
                    name="uppercase",
                    description="Uppercase text.",
                    parameters={
                        "type": "object",
                        "properties": {"text": {"type": "string"}},
                        "required": ["text"],
                    },
                    handler=uppercase,
                )
            },
        )
    )

    assert runtime.list_tools()[0].name == "uppercase"

    result = runtime.run_tool("uppercase", {"text": "runtime"})

    assert result.success is True
    assert result.name == "uppercase"
    assert result.output == {"value": "RUNTIME"}


def test_runtime_wraps_registered_host_tool_errors(tmp_path):
    skills_root = tmp_path / "skills"
    skills_root.mkdir()

    def fail(_args):
        raise RuntimeError("boom")

    runtime = SkillRuntime(
        SkillRuntimeConfig(
            skills_dir=skills_root,
            tools={
                "fail": SkillRuntimeTool(
                    name="fail",
                    description="Fail predictably.",
                    handler=fail,
                )
            },
        )
    )

    result = runtime.run_tool("fail", {})

    assert result.success is False
    assert result.name == "fail"
    assert result.error == "boom"
