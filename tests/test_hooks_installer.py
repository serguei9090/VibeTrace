"""Unit tests for automated Git hook and Lefthook installation/uninstallation."""

from __future__ import annotations

from pathlib import Path

import pytest

from vibetrace.cli import main
from vibetrace.config import trust_repo_path
from vibetrace.indexer.hooks import (
    detect_hook_provider,
    get_hooks_status,
    install_git_hooks,
    install_lefthook_config,
    uninstall_hooks,
)


def test_detect_hook_provider(tmp_path: Path) -> None:
    """Verify correct provider detection for Lefthook, native Git, and unversioned folders."""
    # 1. Empty folder
    assert detect_hook_provider(tmp_path) == "none"

    # 2. Git repo
    (tmp_path / ".git").mkdir()
    assert detect_hook_provider(tmp_path) == "git"

    # 3. Lefthook repo
    (tmp_path / "lefthook.yml").write_text("pre-commit:\n  commands: {}\n")
    assert detect_hook_provider(tmp_path) == "lefthook"


def test_install_lefthook_lifecycle(tmp_path: Path) -> None:
    """Verify appending post-commit & post-merge to lefthook.yml and clean removal."""
    lh_file = tmp_path / "lefthook.yml"
    lh_file.write_text("pre-commit:\n  commands:\n    lint:\n      run: ruff check\n")

    # Install
    ok, _msg = install_lefthook_config(tmp_path)
    assert ok is True
    content = lh_file.read_text()
    assert "post-commit:" in content
    assert "post-merge:" in content
    assert "vibetrace-sync" in content
    assert "pre-commit:" in content

    # Idempotent install
    ok_second, msg_second = install_lefthook_config(tmp_path)
    assert ok_second is True
    assert "already configured" in msg_second

    # Inspect status
    st = get_hooks_status(tmp_path)
    assert st["lefthook"]["configured"] is True

    # Uninstall
    ok_un, _msg_un = uninstall_hooks(tmp_path)
    assert ok_un is True
    content_after = lh_file.read_text()
    assert "vibetrace" not in content_after
    assert "pre-commit:" in content_after


def test_install_git_hooks_lifecycle(tmp_path: Path) -> None:
    """Verify native Git hook script generation into .git/hooks and clean removal."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()

    # Install
    ok, _msg = install_git_hooks(tmp_path)
    assert ok is True

    hooks_dir = git_dir / "hooks"
    pc = hooks_dir / "post-commit"
    pm = hooks_dir / "post-merge"
    assert pc.exists()
    assert pm.exists()
    assert "vibetrace" in pc.read_text()
    assert "vibetrace" in pm.read_text()

    # Idempotent install
    ok_second, _msg_second = install_git_hooks(tmp_path)
    assert ok_second is True

    # Inspect status
    st = get_hooks_status(tmp_path)
    assert st["git"]["post_commit"] is True
    assert st["git"]["post_merge"] is True

    # Uninstall
    ok_un, _msg_un = uninstall_hooks(tmp_path)
    assert ok_un is True
    assert "vibetrace" not in pc.read_text()
    assert "vibetrace" not in pm.read_text()


def test_cli_hooks_commands(tmp_path: Path) -> None:
    """Test CLI commands: vibetrace hooks status, install, and uninstall."""
    (tmp_path / ".git").mkdir()

    # CLI status
    assert main(["hooks", "status", "--path", str(tmp_path)]) == 0

    # CLI install
    assert main(["hooks", "install", "--path", str(tmp_path), "--provider", "git"]) == 0

    # CLI status (verified)
    assert main(["hooks", "status", "--path", str(tmp_path), "--json"]) == 0

    # CLI uninstall
    assert main(["hooks", "uninstall", "--path", str(tmp_path)]) == 0


def _populate_valid_git_metadata(git_dir: Path) -> None:
    """Create minimal genuine Git metadata inside a directory."""
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git_dir / "config").write_text("[core]\n\trepositoryformatversion = 0\n", encoding="utf-8")


def test_rejects_untrusted_relative_gitdir_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Untrusted relative gitdir traversal must fail without creating files outside project_root."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    proj = tmp_path / "proj"
    proj.mkdir()
    outside = tmp_path / "canary_outside"
    (proj / ".git").write_text("gitdir: ../canary_outside\n", encoding="utf-8")

    # 1. Non-existent target: install, uninstall, status, and CLI must reject without creating dir
    ok, msg = install_git_hooks(proj)
    assert ok is False
    assert "does not exist" in msg
    assert not outside.exists()

    ok_un, msg_un = uninstall_hooks(proj)
    assert ok_un is False
    assert "does not exist" in msg_un
    assert not outside.exists()

    st = get_hooks_status(proj)
    assert st["git"]["hooks_dir"] is None
    assert st["git"]["post_commit"] is False

    assert main(["hooks", "install", "--provider", "git", "--path", str(proj)]) == 1
    assert not outside.exists()

    # 2. Existing external directory with valid Git metadata, still untrusted
    _populate_valid_git_metadata(outside)
    ok_meta, msg_meta = install_git_hooks(proj)
    assert ok_meta is False
    assert "untrusted" in msg_meta.lower()
    assert not (outside / "hooks").exists()

    ok_un_meta, msg_un_meta = uninstall_hooks(proj)
    assert ok_un_meta is False
    assert "untrusted" in msg_un_meta.lower()


def test_rejects_untrusted_absolute_external_gitdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Untrusted absolute external gitdir must be rejected without modifying external hooks."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    proj = tmp_path / "proj"
    proj.mkdir()
    outside_git = tmp_path / "outside_git"
    _populate_valid_git_metadata(outside_git)
    outside_hooks = outside_git / "hooks"
    outside_hooks.mkdir()
    existing_hook = outside_hooks / "post-commit"
    original_text = "#!/bin/sh\necho vibetrace-outside\n"
    existing_hook.write_text(original_text, encoding="utf-8")

    (proj / ".git").write_text(f"gitdir: {outside_git}\n", encoding="utf-8")

    ok, msg = install_git_hooks(proj)
    assert ok is False
    assert "untrusted" in msg.lower()
    assert existing_hook.read_text(encoding="utf-8") == original_text
    assert not (outside_hooks / "post-merge").exists()

    ok_un, msg_un = uninstall_hooks(proj)
    assert ok_un is False
    assert "untrusted" in msg_un.lower()
    assert existing_hook.read_text(encoding="utf-8") == original_text

    st = get_hooks_status(proj)
    assert st["git"]["hooks_dir"] is None
    assert st["git"]["post_commit"] is False


def test_rejects_untrusted_and_invalid_external_commondir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """External commondir must fail when untrusted or missing valid Git metadata."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    proj = tmp_path / "proj"
    proj.mkdir()
    internal_git = proj / ".git-worktree-meta"
    internal_git.mkdir()
    outside_common = tmp_path / "outside_common"
    outside_common.mkdir()

    (proj / ".git").write_text("gitdir: .git-worktree-meta\n", encoding="utf-8")
    (internal_git / "commondir").write_text(f"{outside_common}\n", encoding="utf-8")

    # Invalid metadata in external commondir
    ok, msg = install_git_hooks(proj)
    assert ok is False
    assert "valid Git metadata" in msg
    assert not (outside_common / "hooks").exists()

    # Valid metadata in external commondir, still untrusted
    _populate_valid_git_metadata(outside_common)
    ok_untrusted, msg_untrusted = install_git_hooks(proj)
    assert ok_untrusted is False
    assert "untrusted" in msg_untrusted.lower()
    assert not (outside_common / "hooks").exists()

    # Once trusted, valid worktree commondir succeeds for install, status, and uninstall
    trust_repo_path(proj)
    ok_trusted, _msg_trusted = install_git_hooks(proj)
    assert ok_trusted is True
    assert (outside_common / "hooks" / "post-commit").exists()
    assert (outside_common / "hooks" / "post-merge").exists()

    st = get_hooks_status(proj)
    assert st["git"]["post_commit"] is True
    assert st["git"]["post_merge"] is True

    ok_un, _msg_un = uninstall_hooks(proj)
    assert ok_un is True
    assert "vibetrace" not in (outside_common / "hooks" / "post-commit").read_text(encoding="utf-8")


def test_rejects_symlinked_git_and_hook_targets(tmp_path: Path) -> None:
    """Symlinked .git, .git/hooks, and hook script targets must be rejected safely."""
    # 1. Symlinked .git directory
    proj_sym_git = tmp_path / "proj_sym_git"
    proj_sym_git.mkdir()
    outside_git = tmp_path / "outside_git"
    _populate_valid_git_metadata(outside_git)
    (proj_sym_git / ".git").symlink_to(outside_git, target_is_directory=True)

    ok, msg = install_git_hooks(proj_sym_git)
    assert ok is False
    assert "symlink" in msg.lower()
    assert not (outside_git / "hooks").exists()

    ok_un, msg_un = uninstall_hooks(proj_sym_git)
    assert ok_un is False
    assert "symlink" in msg_un.lower()

    assert get_hooks_status(proj_sym_git)["git"]["hooks_dir"] is None

    # 2. Symlinked .git/hooks directory
    proj_sym_hooks = tmp_path / "proj_sym_hooks"
    (proj_sym_hooks / ".git").mkdir(parents=True)
    outside_hooks = tmp_path / "outside_hooks"
    outside_hooks.mkdir()
    (proj_sym_hooks / ".git" / "hooks").symlink_to(outside_hooks, target_is_directory=True)

    ok_h, msg_h = install_git_hooks(proj_sym_hooks)
    assert ok_h is False
    assert "symlink" in msg_h.lower()
    assert not (outside_hooks / "post-commit").exists()

    ok_h_un, msg_h_un = uninstall_hooks(proj_sym_hooks)
    assert ok_h_un is False
    assert "symlink" in msg_h_un.lower()

    # 3. Symlinked post-commit pointing to an existing external file
    proj_sym_file = tmp_path / "proj_sym_file"
    hooks_dir = proj_sym_file / ".git" / "hooks"
    hooks_dir.mkdir(parents=True)
    outside_target = tmp_path / "outside_secret.sh"
    outside_target.write_text("#!/bin/sh\necho vibetrace-secret\n", encoding="utf-8")
    (hooks_dir / "post-commit").symlink_to(outside_target)

    ok_f, msg_f = install_git_hooks(proj_sym_file)
    assert ok_f is False
    assert "symlink" in msg_f.lower()
    assert outside_target.read_text(encoding="utf-8") == "#!/bin/sh\necho vibetrace-secret\n"
    assert not (hooks_dir / "post-merge").exists()

    ok_f_un, msg_f_un = uninstall_hooks(proj_sym_file)
    assert ok_f_un is False
    assert "symlink" in msg_f_un.lower()
    assert outside_target.read_text(encoding="utf-8") == "#!/bin/sh\necho vibetrace-secret\n"

    st_f = get_hooks_status(proj_sym_file)
    assert st_f["git"]["post_commit"] is False

    # 4. Dangling symlink for post-commit pointing outside project_root
    proj_dangling = tmp_path / "proj_dangling"
    dangling_hooks = proj_dangling / ".git" / "hooks"
    dangling_hooks.mkdir(parents=True)
    dangling_target = tmp_path / "never_created.sh"
    (dangling_hooks / "post-commit").symlink_to(dangling_target)

    ok_d, msg_d = install_git_hooks(proj_dangling)
    assert ok_d is False
    assert "symlink" in msg_d.lower()
    assert not dangling_target.exists()
    assert not (dangling_hooks / "post-merge").exists()
