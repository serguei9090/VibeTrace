"""Tests for CodeChangeHandler post-sync single-flight coalescing, scoping, and shutdown."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from vibetrace.docs.service import DocCatalogManager
from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.watcher import CodeChangeHandler, start_observer, stop_observer


def _make_event(src_path: Path, *, is_directory: bool = False, dest_path: Path | None = None):
    event = MagicMock()
    event.is_directory = is_directory
    event.src_path = str(src_path)
    if dest_path is not None:
        event.dest_path = str(dest_path)
    return event


def _wait_for(predicate, timeout: float = 5.0, interval: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def test_post_sync_single_flight_coalesces_overlapping_saves(tmp_path: Path) -> None:
    """Overlapping saves slower than debounce must never run concurrent post-sync passes."""
    db = IndexerDB(str(tmp_path / "single_flight.db"))
    notify_count = 0
    notify_lock = threading.Lock()

    def on_change() -> None:
        nonlocal notify_count
        with notify_lock:
            notify_count += 1

    handler = CodeChangeHandler(
        db,
        on_change=on_change,
        root_path=str(tmp_path),
        debounce_seconds=0.05,
    )

    state_lock = threading.Lock()
    active_passes = 0
    peak_concurrency = 0
    overlapping_entries = 0
    total_passes = 0

    def slow_centrality() -> None:
        nonlocal active_passes, peak_concurrency, overlapping_entries, total_passes
        with state_lock:
            if active_passes > 0:
                overlapping_entries += 1
            active_passes += 1
            peak_concurrency = max(peak_concurrency, active_passes)
            total_passes += 1
        try:
            time.sleep(0.16)
        finally:
            with state_lock:
                active_passes -= 1

    try:
        with (
            patch.object(db, "update_centrality_scores", side_effect=slow_centrality),
            patch("vibetrace.indexer.lsp_bridge.LSPDaemonManager.get_client", return_value=None),
        ):
            # Trigger 8 saves spaced 0.06s apart (> 0.05s debounce, < 0.16s refresh)
            for idx in range(8):
                handler._schedule_post_sync(modified_file=f"mod_{idx}.py")
                if idx < 7:
                    time.sleep(0.06)

            assert _wait_for(
                lambda: not handler._post_sync_running and handler._debounce_timer is None,
                timeout=5.0,
            )

        assert peak_concurrency == 1
        assert overlapping_entries == 0
        assert 2 <= total_passes <= 4
        assert notify_count == total_passes
    finally:
        handler.stop()
        db.close()


def test_on_modified_scopes_lsp_and_structural_events_trigger_full_scan(tmp_path: Path) -> None:
    """on_modified passes dirty relative paths; structural events pass None; doc-only skips LSP."""
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".vibetrace").mkdir()
    docs_dir = proj / "docs"
    docs_dir.mkdir()
    DocCatalogManager.add_path("core", "docs", project_root=proj)

    file_a = proj / "a.py"
    file_b = proj / "b.py"
    file_a.write_text("def a():\n    return 1\n", encoding="utf-8")
    file_b.write_text("def b():\n    return 2\n", encoding="utf-8")

    db = IndexerDB(str(proj / ".vibetrace" / "vibetrace.db"))
    notified = threading.Event()
    notify_count = 0

    def on_change() -> None:
        nonlocal notify_count
        notify_count += 1
        notified.set()

    handler = CodeChangeHandler(
        db,
        on_change=on_change,
        root_path=str(proj),
        debounce_seconds=0.05,
    )

    recorded_modified_files: list[list[str] | set[str] | None] = []
    mock_lsp = MagicMock()

    def fake_resolve(
        _db,
        _root,
        _client,
        verbose: bool = False,
        modified_files: list[str] | set[str] | None = None,
    ) -> int:
        recorded_modified_files.append(modified_files)
        return 0

    try:
        with (
            patch(
                "vibetrace.indexer.lsp_bridge.LSPDaemonManager.get_client", return_value=mock_lsp
            ),
            patch(
                "vibetrace.indexer.lsp_bridge.resolve_unresolved_edges", side_effect=fake_resolve
            ),
            patch.object(db, "update_centrality_scores"),
        ):
            # 1. Routine modifications accumulate dirty relative paths
            notified.clear()
            handler.on_modified(_make_event(file_a))
            handler.on_modified(_make_event(file_b))
            assert notified.wait(timeout=3.0)
            assert _wait_for(lambda: not handler._post_sync_running)
            assert len(recorded_modified_files) == 1
            assert recorded_modified_files[-1] is not None
            assert set(recorded_modified_files[-1]) == {"a.py", "b.py"}

            # 2. Structural creation triggers full scan (modified_files=None)
            notified.clear()
            file_c = proj / "c.py"
            file_c.write_text("def c():\n    return 3\n", encoding="utf-8")
            handler.on_created(_make_event(file_c))
            assert notified.wait(timeout=3.0)
            assert _wait_for(lambda: not handler._post_sync_running)
            assert len(recorded_modified_files) == 2
            assert recorded_modified_files[-1] is None

            # 3. Structural move triggers full scan (modified_files=None)
            notified.clear()
            file_c_moved = proj / "c_renamed.py"
            file_c.rename(file_c_moved)
            handler.on_moved(_make_event(file_c, dest_path=file_c_moved))
            assert notified.wait(timeout=3.0)
            assert _wait_for(lambda: not handler._post_sync_running)
            assert len(recorded_modified_files) == 3
            assert recorded_modified_files[-1] is None

            # 4. Structural deletion triggers full scan (modified_files=None)
            notified.clear()
            file_c_moved.unlink()
            handler.on_deleted(_make_event(file_c_moved))
            assert notified.wait(timeout=3.0)
            assert _wait_for(lambda: not handler._post_sync_running)
            assert len(recorded_modified_files) == 4
            assert recorded_modified_files[-1] is None

            # 5. Doc-only modification skips LSP resolution while still notifying
            notified.clear()
            doc_file = docs_dir / "guide.md"
            doc_file.write_text("# Guide\n\nInitial docs.\n", encoding="utf-8")
            prev_lsp_calls = len(recorded_modified_files)
            prev_notify = notify_count
            handler.on_modified(_make_event(doc_file))
            assert notified.wait(timeout=3.0)
            assert _wait_for(lambda: not handler._post_sync_running)
            assert len(recorded_modified_files) == prev_lsp_calls
            assert notify_count == prev_notify + 1

            # 6. Mixed modification + deletion within debounce upgrades to full scan
            notified.clear()
            file_a.write_text("def a():\n    return 10\n", encoding="utf-8")
            handler.on_modified(_make_event(file_a))
            file_b.unlink()
            handler.on_deleted(_make_event(file_b))
            assert notified.wait(timeout=3.0)
            assert _wait_for(lambda: not handler._post_sync_running)
            assert len(recorded_modified_files) == prev_lsp_calls + 1
            assert recorded_modified_files[-1] is None
    finally:
        handler.stop()
        db.close()


def test_stop_and_stop_observer_wait_for_inflight_pass_and_prevent_followup(
    tmp_path: Path,
) -> None:
    """stop() and stop_observer() join any active post-sync pass and prevent follow-up passes."""
    # Part 1: Direct handler.stop()
    db1 = IndexerDB(str(tmp_path / "shutdown_handler.db"))
    pass_started = threading.Event()
    allow_finish = threading.Event()
    pass_finished = threading.Event()
    pass_count = 0
    notify_count = 0

    def slow_centrality_1() -> None:
        nonlocal pass_count
        pass_count += 1
        pass_started.set()
        allow_finish.wait(timeout=5.0)
        pass_finished.set()

    def on_change_1() -> None:
        nonlocal notify_count
        notify_count += 1

    handler = CodeChangeHandler(
        db1,
        on_change=on_change_1,
        root_path=str(tmp_path),
        debounce_seconds=0.02,
    )

    with (
        patch.object(db1, "update_centrality_scores", side_effect=slow_centrality_1),
        patch("vibetrace.indexer.lsp_bridge.LSPDaemonManager.get_client", return_value=None),
        patch("vibetrace.indexer.lsp_bridge.LSPDaemonManager.stop_client") as mock_stop_client,
    ):
        handler._schedule_post_sync(modified_file="a.py")
        assert pass_started.wait(timeout=3.0)

        # Queue a follow-up change while pass 1 is active
        handler._schedule_post_sync(modified_file="b.py")
        assert handler._post_sync_rerun is True

        stop_returned = threading.Event()

        def call_stop() -> None:
            handler.stop(timeout=5.0)
            stop_returned.set()

        stopper = threading.Thread(target=call_stop)
        stopper.start()

        # stop() must wait while the active pass is still running
        time.sleep(0.08)
        assert not stop_returned.is_set()

        allow_finish.set()
        stopper.join(timeout=5.0)
        assert stop_returned.is_set()
        assert pass_finished.is_set()
        assert not handler._post_sync_running
        assert pass_count == 1
        assert notify_count == 0  # Shutdown skips stale notify
        mock_stop_client.assert_called_once_with(handler.root_path)

        # Scheduling after stop() must not start any new timers
        handler._schedule_post_sync(modified_file="c.py")
        assert handler._debounce_timer is None
        time.sleep(0.08)
        assert pass_count == 1

    db1.close()

    # Part 2: stop_observer() joins active pass before db.close()
    db2 = IndexerDB(str(tmp_path / "shutdown_observer.db"))
    obs_started = threading.Event()
    obs_allow_finish = threading.Event()
    obs_finished = threading.Event()
    obs_passes = 0

    def slow_centrality_2() -> None:
        nonlocal obs_passes
        obs_passes += 1
        obs_started.set()
        obs_allow_finish.wait(timeout=5.0)
        obs_finished.set()

    observer = start_observer(str(tmp_path), db2)
    obs_handler: CodeChangeHandler = observer._event_handler  # type: ignore[attr-defined]
    obs_handler.debounce_seconds = 0.02

    with (
        patch.object(db2, "update_centrality_scores", side_effect=slow_centrality_2),
        patch("vibetrace.indexer.lsp_bridge.LSPDaemonManager.get_client", return_value=None),
        patch("vibetrace.indexer.lsp_bridge.LSPDaemonManager.stop_client"),
    ):
        obs_handler._schedule_post_sync(modified_file="x.py")
        assert obs_started.wait(timeout=3.0)
        obs_handler._schedule_post_sync(modified_file="y.py")

        release_timer = threading.Timer(0.1, obs_allow_finish.set)
        release_timer.start()
        try:
            stop_observer(observer)
        finally:
            release_timer.join(timeout=2.0)

        assert obs_finished.is_set()
        assert not obs_handler._post_sync_running
        assert obs_passes == 1

    db2.close()
