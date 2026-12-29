"""Tests for workspace initialization, .gitignore configuration, and skill installation."""

from __future__ import annotations

import json
from pathlib import Path

from vibetrace.cli import main
from vibetrace.skill_installer import (
    configure_gitignore,
    get_bundled_skill_content,
    initialize_workspace,
    install_skill,
)


def test_get_bundled_skill_content() -> None:
    """Verify bundled SKILL.md can be read and contains core workflow instructions."""
    content = get_bundled_skill_content()
    assert "# VibeTrace Navigator Skill" in content
    assert "vibetrace-navigator" in content
    assert "Step 1: Locate Symbols" in content


def test_configure_gitignore_idempotent(tmp_path: Path) -> None:
    """Verify configure_gitignore adds missing patterns and avoids duplicates on re-run."""
    # 1. Clean directory without .gitignore
    added = configure_gitignore(tmp_path)
    assert len(added) == 7
    assert "vibetrace.db" in added
    assert ".vibetrace/*" in added

    content = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "vibetrace.db" in content
    assert "vibetrace.db-wal" in content

    # 2. Re-run: should be a no-op (no duplicates)
    added_second = configure_gitignore(tmp_path)
    assert len(added_second) == 0

    # 3. Existing .gitignore with pre-existing rules
    other_path = tmp_path / "subdir"
    other_path.mkdir()
    (other_path / ".gitignore").write_text("node_modules/\n.env\n", encoding="utf-8")
    added_third = configure_gitignore(other_path)
    assert len(added_third) == 7

    content_third = (other_path / ".gitignore").read_text(encoding="utf-8")
    assert "node_modules/" in content_third
    assert "vibetrace.db" in content_third


def test_install_skill_workspace(tmp_path: Path) -> None:
    """Verify install_skill writes SKILL.md into .agents/skills/vibetrace-navigator."""
    installed = install_skill(tmp_path)
    assert len(installed) >= 1
    skill_file = tmp_path / ".agents" / "skills" / "vibetrace-navigator" / "SKILL.md"
    assert skill_file.is_file()
    assert "# VibeTrace Navigator Skill" in skill_file.read_text(encoding="utf-8")


def test_install_skill_mirrors_claude_when_present(tmp_path: Path) -> None:
    """Verify install_skill also populates .claude/skills if .claude directory exists."""
    (tmp_path / ".claude").mkdir()
    installed = install_skill(tmp_path)
    assert len(installed) == 2
    claude_skill = tmp_path / ".claude" / "skills" / "vibetrace-navigator" / "SKILL.md"
    assert claude_skill.is_file()


def test_initialize_workspace_e2e(tmp_path: Path) -> None:
    """Verify full initialize_workspace sets up gitignore, skills, and local db."""
    # Create sample source file
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "calculator.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )

    res = initialize_workspace(tmp_path)
    assert res["gitignore_updated"] is True
    assert (tmp_path / ".gitignore").is_file()
    assert (tmp_path / ".agents" / "skills" / "vibetrace-navigator" / "SKILL.md").is_file()

    # Local database must reside in .vibetrace/, completely isolated
    local_db = Path(res["db_path"])
    assert local_db.is_file()
    assert local_db == tmp_path / ".vibetrace" / "vibetrace.db"
    assert res["node_count"] >= 1


def test_cli_init_command(tmp_path: Path, capsys) -> None:
    """Verify CLI `vibetrace init <path> --no-index --json` runs cleanly."""
    exit_code = main(["init", str(tmp_path), "--no-index", "--json"])
    assert exit_code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["indexed"] is False
    assert (tmp_path / ".gitignore").is_file()
    assert (tmp_path / ".agents" / "skills" / "vibetrace-navigator" / "SKILL.md").is_file()


def test_cli_skill_install_command(tmp_path: Path, capsys) -> None:
    """Verify CLI `vibetrace skill install --path <path> --json` runs cleanly."""
    exit_code = main(["skill", "install", "--path", str(tmp_path), "--json"])
    assert exit_code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["status"] == "ok"
    assert len(payload["installed_paths"]) >= 1


def test_cli_init_interactive_answers(tmp_path: Path, monkeypatch) -> None:
    """Verify interactive answers for test exclusion, embeddings, and sonar in init."""
    import tomllib
    from unittest.mock import patch

    # Answers: exclude_tests: 'n'; enable_embeddings: 'y'; device: 'gpu';
    #          enable_sonar: 'y'; install_lsp: 'n'; lsp choice: '' (skip)
    inputs = iter(["n", "y", "gpu", "y", "n", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    # Mock isatty to simulate terminal
    with patch("sys.stdin.isatty", return_value=True):
        exit_code = main(["init", str(tmp_path), "--no-index", "--interactive"])
        assert exit_code == 0

    cfg_file = tmp_path / ".vibetrace.toml"
    assert cfg_file.is_file()
    with cfg_file.open("rb") as f:
        data = tomllib.load(f)

    assert data["quality"]["include_tests"] is True
    assert data["vectors"]["codebase"] is True
    assert data["vectors"]["device"] == "gpu"
    assert data["quality"]["enable_sonar"] is True
    assert data["security"]["enable_semgrep"] is True
    assert data["security"]["enable_trivy"] is True


def test_cli_init_default_automatic_on_tty(tmp_path: Path, monkeypatch) -> None:
    """Bare `vibetrace init` must run automatically without prompting even on a TTY."""
    from unittest.mock import patch

    def fail_if_prompted(_prompt: str = "") -> str:
        raise AssertionError("bare `vibetrace init` must not call input()")

    monkeypatch.setattr("builtins.input", fail_if_prompted)
    with patch("sys.stdin.isatty", return_value=True):
        exit_code = main(["init", str(tmp_path), "--no-index"])
        assert exit_code == 0

    assert (tmp_path / ".agents" / "skills" / "vibetrace-navigator" / "SKILL.md").is_file()
    assert (tmp_path / ".vibetrace.toml").is_file()

    import tomllib

    with (tmp_path / ".vibetrace.toml").open("rb") as f:
        data = tomllib.load(f)
    assert data["vectors"]["device"] == "gpu"
    assert data["lsp"]["bin_dir"] == ".vibetrace/bin"


def test_initialize_workspace_generates_detected_lsp_blocks(tmp_path: Path) -> None:
    """Verify init emits local mode for Python and global mode for system toolchain Rust."""
    import tomllib

    (tmp_path / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8"
    )

    initialize_workspace(tmp_path, no_index=True)
    with (tmp_path / ".vibetrace.toml").open("rb") as f:
        data = tomllib.load(f)

    assert data["lsp"]["servers"]["python"]["mode"] == "local"
    assert data["lsp"]["servers"]["rust"]["mode"] == "global"


def test_cli_init_yes_and_interactive_mutually_exclusive(capsys) -> None:
    """Running `vibetrace init --yes --interactive` must fail with a usage error."""
    import pytest

    with pytest.raises(SystemExit) as exc_info:
        main(["init", "--yes", "--interactive"])

    assert exc_info.value.code == 2
    err = capsys.readouterr().err
    assert "not allowed with argument" in err


def test_cli_init_interactive_non_tty_exits_with_guidance(tmp_path: Path, capsys) -> None:
    """Running `vibetrace init --interactive` on non-TTY stdin must fail with guidance."""
    from unittest.mock import patch

    with patch("sys.stdin.isatty", return_value=False):
        exit_code = main(["init", str(tmp_path), "--no-index", "--interactive"])

    assert exit_code == 1
    err = capsys.readouterr().err
    assert "requires an interactive TTY" in err
    assert "--yes" in err
    assert not (tmp_path / ".vibetrace.toml").exists()


def test_cli_init_interactive_existing_config_skip_and_overwrite(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Interactive init on an existing .vibetrace.toml informs the user and supports overwrite."""
    import tomllib
    from unittest.mock import patch

    # First initialize with defaults (embeddings=False, sonar=False)
    assert main(["init", str(tmp_path), "--no-index"]) == 0
    capsys.readouterr()

    # 1. Decline overwrite -> clear explanation, config preserved
    inputs_skip = iter(["n"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs_skip))
    with patch("sys.stdin.isatty", return_value=True):
        code_skip = main(["init", str(tmp_path), "--no-index", "--interactive"])

    assert code_skip == 0
    out_skip = capsys.readouterr().out
    assert "Found existing configuration" in out_skip
    assert "Keeping existing .vibetrace.toml" in out_skip
    with (tmp_path / ".vibetrace.toml").open("rb") as f:
        data_skip = tomllib.load(f)
    assert data_skip["vectors"]["codebase"] is False
    assert data_skip["quality"]["enable_sonar"] is False

    # 2. Confirm overwrite -> prompts run and .vibetrace.toml is updated
    inputs_overwrite = iter(["y", "n", "y", "cpu", "y", "n", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs_overwrite))
    with patch("sys.stdin.isatty", return_value=True):
        code_overwrite = main(["init", str(tmp_path), "--no-index", "--interactive"])

    assert code_overwrite == 0
    with (tmp_path / ".vibetrace.toml").open("rb") as f:
        data_updated = tomllib.load(f)
    assert data_updated["quality"]["include_tests"] is True
    assert data_updated["vectors"]["codebase"] is True
    assert data_updated["vectors"]["device"] == "cpu"
    assert data_updated["quality"]["enable_sonar"] is True


def test_cli_init_go_and_python_uniform_lsp_hint_without_auto_install(
    tmp_path: Path, capsys
) -> None:
    """Default init never invokes cmd_tools and prints a uniform LSP hint across ecosystems."""
    from unittest.mock import patch

    go_proj = tmp_path / "go_repo"
    go_proj.mkdir()
    (go_proj / "go.mod").write_text("module example.com/demo\n", encoding="utf-8")

    py_proj = tmp_path / "py_repo"
    py_proj.mkdir()
    (py_proj / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")

    with (
        patch("vibetrace.cli_tools.cmd_tools") as mock_cmd_tools,
        patch("vibetrace.indexer.lsp_bridge.get_lsp_command_for_language", return_value=None),
    ):
        assert main(["init", str(go_proj), "--no-index"]) == 0
        go_out = capsys.readouterr().out

        assert main(["init", str(py_proj), "--no-index"]) == 0
        py_out = capsys.readouterr().out

    mock_cmd_tools.assert_not_called()
    assert "LSP Tip" in go_out
    assert "go" in go_out
    assert "vibetrace tools install-lsp" in go_out
    assert "LSP Tip" in py_out
    assert "python" in py_out
    assert "vibetrace tools install-lsp" in py_out


def test_cli_init_output_shows_concise_next_steps(tmp_path: Path, capsys) -> None:
    """Post-init output replaces the 17-command Major Modules block with 2-3 next-step commands."""
    assert main(["init", str(tmp_path), "--no-index"]) == 0
    out = capsys.readouterr().out
    assert "Major Modules:" not in out
    assert "Next steps:" in out
    next_steps_section = out.split("Next steps:", maxsplit=1)[1]
    example_lines = [
        line.strip()
        for line in next_steps_section.splitlines()
        if line.strip().startswith("vibetrace ")
    ]
    assert 2 <= len(example_lines) <= 3


def test_top_level_help_groups_commands_and_leads_examples_with_init() -> None:
    """Top-level help groups all subcommands, starts examples with init, and clarifies deps."""
    import argparse

    from vibetrace.cli import TOP_LEVEL_COMMAND_GROUPS, build_parser

    parser = build_parser()
    help_text = parser.format_help()

    sub_action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    all_commands = set(sub_action.choices.keys())
    grouped_commands = {cmd for _heading, cmds in TOP_LEVEL_COMMAND_GROUPS for cmd in cmds}
    assert grouped_commands == all_commands

    for heading, _cmds in TOP_LEVEL_COMMAND_GROUPS:
        assert f"{heading}:" in help_text

    assert "Other Commands:" not in help_text

    examples_section = help_text.split("examples:", maxsplit=1)[1]
    example_lines = [
        line.strip()
        for line in examples_section.splitlines()
        if line.strip().startswith("vibetrace ")
    ]
    assert 4 <= len(example_lines) <= 6
    assert example_lines[0].startswith("vibetrace init")

    assert "Inspect file-level imports" in help_text
    assert "Inspect lockfile package graphs" in help_text
