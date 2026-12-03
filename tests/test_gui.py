"""Baseline GUI tests for XDeleterWindow.

NOTE: These tests require `pytest-qt` and run with `QT_QPA_PLATFORM=offscreen`
or under `xvfb-run`. They use qtbot ONLY for QApplication lifecycle and do NOT
use qtbot.add_widget() due to PySide6 6.9.x offscreen teardown hangs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMessageBox

from kusamushiri.follows import FollowRecord, UnfollowRequest, UnfollowResult
from kusamushiri.gui import XDeleterWindow, remove_successful_rows
from kusamushiri.gui_follows import CHECKED_AT_COLUMN, LAST_POST_COLUMN, FollowListDialog, format_failures
from kusamushiri.last_posts import FetchLastPostsRequest, LastPostResult, LastPostStore
from kusamushiri.models import (
    CollectRequest,
    ExecuteActionsRequest,
    PostActionResult,
    PostActionTarget,
    PostRecord,
)
from kusamushiri.paths import list_saved_accounts
from kusamushiri.settings import AccountSettingsManager
from kusamushiri.target_read_probe import TargetReadRequest


@pytest.fixture(autouse=True)
def isolated_xdg_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
        directory = tmp_path / variable.lower()
        directory.mkdir()
        monkeypatch.setenv(variable, str(directory))


def _sample(**kw: object) -> PostRecord:
    kwargs = {
        "id": "1",
        "url": "https://x.com/user/status/1",
        "author_username": "user",
        "text": "hello",
        "date": "2026-01-01",
        "likes": 0,
        "replies": 0,
        "has_media": False,
        "is_reply": False,
        "kind": "post",
    }
    kwargs.update(kw)
    return PostRecord(**kwargs)


def _show_and_activate(window: XDeleterWindow) -> None:
    window.show()
    window.activateWindow()
    window.setFocus()
    QApplication.instance().processEvents()
    assert window.isActiveWindow()


@pytest.fixture
def window(qtbot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> XDeleterWindow:
    monkeypatch.setattr("kusamushiri.settings.list_saved_accounts", lambda: [])
    settings = QSettings(str(tmp_path / "gui-settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr("kusamushiri.gui.AccountSettingsManager", lambda: AccountSettingsManager(settings))
    w = XDeleterWindow()
    # DO NOT use qtbot.add_widget() — it hangs on teardown in offscreen
    yield w
    w.set_busy(False)
    w.hide()
    w.deleteLater()
    QApplication.instance().processEvents()


def test_window_title(window: XDeleterWindow, qtbot) -> None:
    assert window.windowTitle() == "Kusamushiri"






def test_set_busy_disables_controls(window: XDeleterWindow, qtbot) -> None:
    window.set_busy(True)
    assert window.start_button.isEnabled() is False
    assert window.account_combo.isEnabled() is False


def test_selected_targets_checked(window: XDeleterWindow, qtbot) -> None:
    window.display_posts([_sample(), _sample(id="2", url="https://x.com/user/status/2")])
    assert len(window._selected_targets()) == 2


def test_selected_targets_unchecked_row(window: XDeleterWindow, qtbot) -> None:
    window.display_posts([_sample(), _sample(id="2", url="https://x.com/user/status/2")])
    window.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert len(window._selected_targets()) == 1


def test_toggle_all(window: XDeleterWindow, qtbot) -> None:
    window.display_posts([_sample(id=str(i)) for i in range(3)])
    window._handle_toggle_all()
    assert len(window._selected_targets()) == 0
    window._handle_toggle_all()
    assert len(window._selected_targets()) == 3


def test_clear_posts(window: XDeleterWindow, qtbot) -> None:
    window.display_posts([_sample()])
    assert window.table.rowCount() == 1
    window._clear_posts()
    assert window.table.rowCount() == 0


def test_display_posts_columns(window: XDeleterWindow, qtbot) -> None:
    window.display_posts([
        _sample(url="https://x.com/user/status/42", text="Hello World", has_media=True),
        _sample(id="99", url="https://x.com/user/status/99", text="Repost",
                kind="repost", is_reply=True, has_media=False),
    ])
    assert window.table.rowCount() == 2
    assert window.table.item(0, 1).text() == "Hello World"
    assert window.table.item(0, 4).text() == "ポスト"
    assert window.table.item(1, 4).text() == "リポスト"


def test_display_posts_formats_iso_datetime(window: XDeleterWindow, qtbot) -> None:
    window.display_posts([_sample(date="2026-01-02T03:04:05.000Z")])

    assert window.table.item(0, 3).text() == "2026-01-02"


@pytest.mark.parametrize("column", [5, 6])
@pytest.mark.parametrize("order", [Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder])
def test_metric_columns_sort_numerically_without_changing_targets(window, column, order):
    posts = [
        _sample(id=str(count), url=f"https://x.com/user/status/{count}", likes=count, replies=count)
        for count in (2, 100, 10)
    ]
    window.display_posts(posts)
    window.table.sortItems(column, order)

    expected = sorted((2, 100, 10), reverse=order == Qt.SortOrder.DescendingOrder)
    assert [int(window.table.item(row, column).text()) for row in range(3)] == expected
    assert [target.url for target in window._selected_targets()] == [
        f"https://x.com/user/status/{count}" for count in expected
    ]


def test_handle_delete_confirmation_emits_request(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted_requests: list[ExecuteActionsRequest] = []
    window.username_input.setText("user")
    window.on_login_checked(True, "user")
    window.display_posts([_sample(url="https://x.com/user/status/42")])
    window.delete_requested.connect(emitted_requests.append)
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        lambda *a, **kw: QMessageBox.StandardButton.Yes,
    )

    window._handle_delete()

    assert len(emitted_requests) == 1
    request = emitted_requests[0]
    assert request.targets == [PostActionTarget(url="https://x.com/user/status/42", kind="post")]
    assert request.expected_viewer == "user" and not request.current_view_only


def test_ctrl_return_shortcut_triggers_delete(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted_requests: list[ExecuteActionsRequest] = []
    window.username_input.setText("user")
    window.on_login_checked(True, "user")
    window.display_posts([_sample(url="https://x.com/user/status/42")])
    window.delete_requested.connect(emitted_requests.append)
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        lambda *a, **kw: QMessageBox.StandardButton.Yes,
    )
    _show_and_activate(window)

    qtbot.keyClick(window, Qt.Key.Key_Return, modifier=Qt.KeyboardModifier.ControlModifier)

    assert len(emitted_requests) == 1


def test_ctrl_r_shortcut_refreshes_search(window: XDeleterWindow, qtbot) -> None:
    emitted_requests: list[object] = []
    window._commit_typed_account(load_settings=False)
    window.username_input.setText("test_user")
    window.on_login_checked(True, "test_user")
    window.collect_requested.connect(emitted_requests.append)
    _show_and_activate(window)

    qtbot.keyClick(window, Qt.Key.Key_R, modifier=Qt.KeyboardModifier.ControlModifier)

    assert len(emitted_requests) == 1


def test_ctrl_return_shortcut_does_nothing_while_busy(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted_requests: list[ExecuteActionsRequest] = []
    dialog_calls: list[str] = []
    window.username_input.setText("user")
    window.on_login_checked(True, "user")
    window.display_posts([_sample(url="https://x.com/user/status/42")])
    window.preview_text.setPlainText("existing preview")
    window.delete_requested.connect(emitted_requests.append)
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        lambda *a, **kw: dialog_calls.append("question") or QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.information",
        lambda *a, **kw: dialog_calls.append("information"),
    )
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.warning",
        lambda *a, **kw: dialog_calls.append("warning"),
    )
    window.set_busy(True)
    _show_and_activate(window)

    qtbot.keyClick(window, Qt.Key.Key_Return, modifier=Qt.KeyboardModifier.ControlModifier)

    assert emitted_requests == []
    assert dialog_calls == []
    assert window.table.rowCount() == 1
    assert window.preview_text.toPlainText() == "existing preview"


def test_ctrl_r_shortcut_does_nothing_while_busy(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted_requests: list[object] = []
    dialog_calls: list[str] = []
    window.username_input.setText("test_user")
    window.on_login_checked(True, "test_user")
    window.display_posts([_sample()])
    window.preview_text.setPlainText("existing preview")
    window.collect_requested.connect(emitted_requests.append)
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        lambda *a, **kw: dialog_calls.append("question") or QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.information",
        lambda *a, **kw: dialog_calls.append("information"),
    )
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.warning",
        lambda *a, **kw: dialog_calls.append("warning"),
    )
    window.set_busy(True)
    _show_and_activate(window)

    qtbot.keyClick(window, Qt.Key.Key_R, modifier=Qt.KeyboardModifier.ControlModifier)

    assert emitted_requests == []
    assert dialog_calls == []
    assert window.table.rowCount() == 1
    assert window.preview_text.toPlainText() == "existing preview"


def test_stop_browser_confirmation_emits_stop_when_accepted(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop_requests: list[None] = []
    window.stop_browser_requested.connect(lambda: stop_requests.append(None))
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        lambda *a, **kw: QMessageBox.StandardButton.Yes,
    )

    window._on_stop_browser_clicked()

    assert stop_requests == [None]
    window.on_browser_stopped()


def test_stop_browser_confirmation_does_not_emit_stop_when_rejected(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop_requests: list[None] = []
    window.stop_browser_requested.connect(lambda: stop_requests.append(None))
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        lambda *a, **kw: QMessageBox.StandardButton.No,
    )

    window._on_stop_browser_clicked()

    assert stop_requests == []


def test_confirm_account_match_returns_true_for_matching_empty_and_none(
    window: XDeleterWindow,
    qtbot,
) -> None:
    window._last_logged_in_username = "test_user"
    window.username_input.setText("@Test_User")
    assert window._confirm_account_match() is True

    window.username_input.setText("")
    assert window._confirm_account_match() is True

    window._last_logged_in_username = None
    window.username_input.setText("other_user")
    assert window._confirm_account_match() is True


def test_confirm_account_match_returns_false_for_rejected_mismatch(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window._last_logged_in_username = "logged_in_user"
    window.username_input.setText("other_user")
    messages: list[str] = []

    def reject(_parent, _title, message, *_args):
        messages.append(message)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", reject)

    assert window._confirm_account_match() is False
    assert "フォロー・いいね・リポストの解除は、ログイン中のアカウントに対して実行されます。" in messages[0]


def test_on_delete_done_removes_successful_rows_without_dialog_hang(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda *a, **kw: None)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", lambda *a, **kw: None)
    window.display_posts([
        _sample(url="https://x.com/user/status/1"),
        _sample(id="2", url="https://x.com/user/status/2"),
    ])

    window.on_delete_done([
        PostActionResult(
            target=PostActionTarget(url="https://x.com/user/status/1", kind="post"),
            action_label="削除",
            success=True,
            error_message=None,
        )
    ])

    assert window.table.rowCount() == 1
    assert window.table.item(0, 2).text() == "https://x.com/user/status/2"


def test_format_failures_returns_labels_urls_and_error_messages() -> None:
    failures = [
        PostActionResult(
            target=PostActionTarget(url="https://x.com/user/status/1", kind="post"),
            action_label="削除",
            success=False,
            error_message="failed",
        ),
        PostActionResult(
            target=PostActionTarget(url="https://x.com/user/status/2", kind="repost"),
            action_label="リポスト解除",
            success=False,
            error_message=None,
        ),
    ]

    assert format_failures(failures) == (
        "[削除] https://x.com/user/status/1\n"
        "  failed\n"
        "[リポスト解除] https://x.com/user/status/2\n"
        "  詳細不明"
    )


def test_remove_successful_rows_removes_matching_targets(window: XDeleterWindow, qtbot) -> None:
    window.display_posts([
        _sample(url="https://x.com/user/status/1"),
        _sample(id="2", url="https://x.com/user/status/2", kind="repost"),
        _sample(id="3", url="https://x.com/user/status/3"),
    ])

    remove_successful_rows(
        window.table,
        [
            PostActionResult(
                target=PostActionTarget(url="https://x.com/user/status/2", kind="repost"),
                action_label="リポスト解除",
                success=True,
                error_message=None,
            ),
            PostActionResult(
                target=PostActionTarget(url="https://x.com/user/status/3", kind="post"),
                action_label="削除",
                success=False,
                error_message="failed",
            ),
        ],
    )

    assert window.table.rowCount() == 2
    assert window.table.item(0, 2).text() == "https://x.com/user/status/1"
    assert window.table.item(1, 2).text() == "https://x.com/user/status/3"


def test_normalize_username(window: XDeleterWindow, qtbot) -> None:
    window.username_input.setText("@test_user")
    assert window._normalized_username_input() == "test_user"


def test_auto_fill_username(window: XDeleterWindow, qtbot) -> None:
    window.username_input.setText("")
    window.on_login_checked(True, "auto_user")
    assert window.username_input.text() == "auto_user"


def test_account_change_clears_preview_and_requires_login(window: XDeleterWindow, qtbot) -> None:
    window.username_input.setText("first")
    window.on_login_checked(True, "first")
    window.display_posts([_sample()])

    window._change_current_account("brand_new_account", load_settings=False)

    assert window.table.rowCount() == 0
    assert window.collect_button.isEnabled() is False
    assert window.delete_button.isEnabled() is False


def test_account_change_stops_running_browser(window: XDeleterWindow, qtbot) -> None:
    stop_requests: list[None] = []
    window.stop_browser_requested.connect(lambda: stop_requests.append(None))
    window._browser_running = True

    window._change_current_account("another_new_account", load_settings=False)

    assert stop_requests == [None]
    assert window._busy is True


def test_add_profile_creates_persistent_isolated_profile(window: XDeleterWindow, qtbot, monkeypatch) -> None:
    window.username_input.setText("old_user")
    window.max_posts_input.setValue(123)
    window.on_login_checked(True, "old_user")
    window.display_posts([_sample()])
    browser_starts: list[str] = []
    window.start_browser_requested.connect(browser_starts.append)
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: (" @new/user ", True))

    window.add_profile_button.click()

    assert window._current_account == "new_user"
    assert window.account_combo.currentText() == "new_user"
    assert list_saved_accounts() == ["new_user"]
    assert window._settings_manager.get_last_account() == "new_user"
    assert window._settings_manager.load_account_settings("default").username == "old_user"
    assert window.username_input.text() == ""
    assert window.max_posts_input.value() == 50
    assert window.table.rowCount() == 0
    assert window.collect_button.isEnabled() is False
    assert browser_starts == []  # Login remains an explicit action.

    window._restore_settings()
    assert window.account_combo.currentText() == "new_user"
    assert window.account_combo.findText("default") >= 0
    assert window.username_input.text() == ""
    window._change_current_account("default", load_settings=True)
    assert window.username_input.text() == "old_user"
    assert window.max_posts_input.value() == 123
    window._change_current_account("new_user", load_settings=True)
    assert window.username_input.text() == ""


@pytest.mark.parametrize("name, accepted", [("", True), ("@", True), ("default", True), ("ignored", False)])
def test_add_profile_rejects_empty_duplicate_or_cancelled_name(
    window: XDeleterWindow, qtbot, monkeypatch, name: str, accepted: bool
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: (name, accepted))
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.warning", lambda *args: warnings.append(args[2]))

    window.add_profile_button.click()

    assert window._current_account == "default"
    assert window.account_combo.count() == 1
    assert list_saved_accounts() == []
    assert len(warnings) == (1 if accepted else 0)


def test_add_profile_rejects_existing_profile_not_in_combo(window: XDeleterWindow, qtbot, monkeypatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: ("already_saved", True))
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(window._settings_manager, "list_accounts", lambda: ["already_saved"])

    window.add_profile_button.click()

    assert window._current_account == "default"
    assert list_saved_accounts() == []
    assert warnings == ["同じ名前のプロファイルが既にあります。"]


def test_add_profile_reports_profile_creation_failure(window: XDeleterWindow, qtbot, monkeypatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: ("new", True))
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.warning", lambda *args: warnings.append(args[2]))

    def fail_to_create(account_name: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("kusamushiri.gui.get_account_profile_dir", fail_to_create)

    window.add_profile_button.click()

    assert window._current_account == "default"
    assert list_saved_accounts() == []
    assert len(warnings) == 1 and "disk full" in warnings[0]


def test_add_profile_stops_active_browser_and_is_disabled_while_busy(
    window: XDeleterWindow, qtbot, monkeypatch
) -> None:
    stop_requests: list[None] = []
    window.stop_browser_requested.connect(lambda: stop_requests.append(None))
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: ("second", True))
    window._browser_running = True

    window.add_profile_button.click()

    assert stop_requests == [None]
    assert window._busy is True
    assert window.add_profile_button.isEnabled() is False
    window._add_profile()  # Even a forced signal must not add another profile.
    assert list_saved_accounts() == ["second"]


def test_partial_browser_start_failure_keeps_profile_management_locked(window, qtbot, monkeypatch) -> None:
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: ("first", True))
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.critical", lambda *args: None)
    window._add_profile()
    window._handle_start_browser()
    window.show_error("navigation failed after launch")
    assert not window.rename_profile_button.isEnabled()
    assert not window.delete_profile_button.isEnabled()
    assert window.stop_button.isEnabled()
    window.on_browser_stopped()
    assert window.rename_profile_button.isEnabled()


def test_profile_management_gui_and_login_label(window, qtbot, monkeypatch) -> None:
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: ("first", True))
    window._add_profile()
    window.on_login_checked(True, "alice")
    assert window.login_account_label.text() == "ログイン中: @alice"
    window._browser_running = True
    window.set_busy(False)
    assert not window.rename_profile_button.isEnabled()
    assert not window.delete_profile_button.isEnabled()
    window._delete_profile()
    assert window._current_account == "first"
    window.on_browser_stopped()
    assert window.login_account_label.text() == "ログイン未確認"
    monkeypatch.setattr("kusamushiri.gui.QInputDialog.getText", lambda *args: ("renamed", True))
    window.rename_profile_button.click()
    assert window._current_account == "renamed"
    assert list_saved_accounts() == ["renamed"]
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.question", lambda *args: QMessageBox.StandardButton.No)
    window.delete_profile_button.click()
    assert list_saved_accounts() == ["renamed"]
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.question", lambda *args: QMessageBox.StandardButton.Yes)
    window.delete_profile_button.click()
    assert list_saved_accounts() == []
    assert window._current_account == "default"
    assert not window.delete_profile_button.isEnabled()
    assert not window.rename_profile_button.isEnabled()


def test_auto_save_timer_uses_configured_interval(window: XDeleterWindow, qtbot) -> None:
    window.auto_save_interval_input.setValue(30)

    assert window._auto_save_timer.isActive() is True
    assert window._auto_save_timer.interval() == 30_000


def test_auto_save_timer_persists_current_settings(window: XDeleterWindow, qtbot, monkeypatch) -> None:
    saved_accounts: list[str] = []
    monkeypatch.setattr(
        window._settings_manager,
        "save_account_settings",
        lambda account_name, settings: saved_accounts.append(account_name),
    )

    window._auto_save_timer.timeout.emit()

    assert saved_accounts == [window._current_account]


def test_ctrl_return_shortcut_does_nothing_while_busy_forced_signal(window: XDeleterWindow, qtbot) -> None:
    emitted_requests: list[ExecuteActionsRequest] = []
    window.username_input.setText("user")
    window.on_login_checked(True, "user")
    window.display_posts([_sample(url="https://x.com/user/status/42")])
    window.delete_requested.connect(emitted_requests.append)
    window.set_busy(True)
    shortcut = next(
        item for item in window.findChildren(QShortcut)
        if item.key().matches(QKeySequence("Ctrl+Return")) == QKeySequence.SequenceMatch.ExactMatch
    )

    shortcut.activated.emit()

    assert shortcut.isEnabled() is False
    assert emitted_requests == []


def test_ctrl_r_shortcut_does_not_change_preview_while_busy_forced_signal(window: XDeleterWindow, qtbot) -> None:
    emitted_requests: list[object] = []
    window._commit_typed_account(load_settings=False)
    window.username_input.setText("test_user")
    window.on_login_checked(True, "test_user")
    window.display_posts([_sample(text="keep this preview")])
    window.table.selectRow(0)
    preview_before = window.preview_text.toPlainText()
    window.collect_requested.connect(emitted_requests.append)
    window.set_busy(True)
    shortcut = next(
        item for item in window.findChildren(QShortcut)
        if item.key().matches(QKeySequence("Ctrl+R")) == QKeySequence.SequenceMatch.ExactMatch
    )

    shortcut.activated.emit()

    assert shortcut.isEnabled() is False
    assert emitted_requests == []
    assert window.preview_text.toPlainText() == preview_before


def test_collect_handler_ignores_direct_requests_while_busy(window: XDeleterWindow, qtbot) -> None:
    emitted_requests: list[object] = []
    window.username_input.setText("test_user")
    window.on_login_checked(True, "test_user")
    window.display_posts([_sample()])
    window.preview_text.setPlainText("keep preview")
    window.collect_requested.connect(emitted_requests.append)
    window.set_busy(True)

    window._handle_collect()

    assert emitted_requests == []
    assert window.table.rowCount() == 1
    assert window.preview_text.toPlainText() == "keep preview"


def test_selection_summary_and_empty_state_follow_model(window, qtbot) -> None:
    _show_and_activate(window)
    assert window.empty_state.isVisible()
    window.display_posts([_sample(), _sample(id="2", url="https://x.com/user/status/2")])
    qtbot.waitUntil(lambda: window.selection_count.text() == "全 2 件 / 処理対象 2 件")
    assert not window.empty_state.isVisible()
    window.select_all_button.click()
    qtbot.waitUntil(lambda: window.selection_count.text() == "全 2 件 / 処理対象 0 件")
    window.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    qtbot.waitUntil(lambda: window.selection_count.text() == "全 2 件 / 処理対象 1 件")
    window._clear_posts()
    qtbot.waitUntil(lambda: window.selection_count.text() == "全 0 件 / 処理対象 0 件")
    assert window.empty_state.isVisible()


def test_empty_state_explains_no_match_and_all_processed(window, qtbot, monkeypatch) -> None:
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda *a, **kw: None)
    _show_and_activate(window)
    window.display_posts([])
    assert window.empty_title.text() == "条件に一致するポストはありませんでした"

    window.display_posts([_sample()])
    window._requested_action_count = 1
    window.on_delete_done([
        PostActionResult(
            target=PostActionTarget(url="https://x.com/user/status/1", kind="post"),
            action_label="削除",
            success=True,
            error_message=None,
        )
    ])
    qtbot.waitUntil(lambda: window.selection_count.text() == "全 0 件 / 処理対象 0 件")
    assert window.empty_state.isVisible()
    assert window.empty_title.text() == "選択した項目をすべて処理しました"


def test_post_text_column_stays_readable(window, qtbot) -> None:
    long_url = "https://x.com/some_very_long_account_name/status/" + "9" * 19
    for size in ((1440, 960), (980, 640)):
        window.resize(*size)
        _show_and_activate(window)
        window.display_posts([_sample(url=long_url, text="本文" * 80)])
        QApplication.processEvents()
        assert window.table.columnWidth(1) >= 240
        assert window.table.columnWidth(1) > window.table.columnWidth(2)


def test_stop_keeps_controls_locked_until_browser_stopped(window, monkeypatch) -> None:
    dialogs: list[str] = []
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.information", lambda *a, **kw: dialogs.append("info")
    )
    window._browser_running = True
    window._login_verified = True
    window.display_posts([_sample(), _sample(id="2", url="https://x.com/user/status/2")])
    window._requested_action_count = 2
    window._stop_browser()

    window.on_delete_done([
        PostActionResult(
            target=PostActionTarget(url="https://x.com/user/status/1", kind="post"),
            action_label="削除",
            success=True,
            error_message=None,
        )
    ])

    assert window._busy
    assert not window.delete_button.isEnabled()
    assert window.status_label.text() == "削除/解除処理を中止: 1 / 2 件成功（1 件未処理）"
    assert dialogs == []
    window.on_browser_stopped()
    assert not window._busy


def test_rate_limited_delete_reports_stop_instead_of_retry(window, monkeypatch) -> None:
    dialogs: list[str] = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", lambda _parent, title, _text: dialogs.append(title))
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.exec", lambda _box: dialogs.append("retry"))
    window.display_posts([_sample(), _sample(id="2", url="https://x.com/user/status/2")])
    window._requested_action_count = 2

    window.on_rate_limited("X の利用制限 (HTTP 429)")
    window.on_delete_done([
        PostActionResult(
            target=PostActionTarget(url="https://x.com/user/status/1", kind="post"),
            action_label="削除",
            success=False,
            error_message="HTTP 429",
        )
    ])

    assert dialogs == ["X の利用制限"]
    assert window.status_label.text() == "削除/解除処理を中止: 0 / 2 件成功（1 件失敗、1 件未処理）"
    assert not window._busy
    assert window._rate_limit_message is None


def test_retry_failed_rechecks_account_match(window, monkeypatch) -> None:
    emitted: list[object] = []
    window.delete_requested.connect(emitted.append)
    window._login_verified = True
    window._last_logged_in_username = "user"
    window.username_input.setText("someone_else")
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question", lambda *a, **kw: QMessageBox.StandardButton.No
    )
    failure = PostActionResult(
        target=PostActionTarget(url="https://x.com/user/status/1", kind="post"),
        action_label="削除",
        success=False,
        error_message="failed",
        failure_kind="retryable",
    )

    window._retry_failed([failure])
    assert emitted == []

    window.username_input.setText("user")
    window._retry_failed([failure])
    assert len(emitted) == 1
    # A one-post retry keeps the confirmed-viewer guard and navigates to the post.
    assert emitted[0].expected_viewer == "user" and not emitted[0].current_view_only
    assert emitted[0].resume is True

    # Complete the first dispatched operation before exercising another retry.
    window.set_busy(False)
    other = PostActionResult(PostActionTarget("https://x.com/user/status/2", "post"), "削除", False, "failed", "retryable")
    window._retry_failed([failure, other])
    assert len(emitted) == 2
    assert emitted[1].expected_viewer is None and not emitted[1].current_view_only


def test_log_starts_collapsed_and_can_expand(window, qtbot) -> None:
    _show_and_activate(window)
    assert not window.log_text.isVisible()
    group = window.log_text.parentWidget()
    group.setChecked(True)
    assert window.log_text.isVisible()
    group.setChecked(False)
    assert not window.log_text.isVisible()


@pytest.mark.parametrize("language", ["ja", "en"])
def test_single_screen_keeps_filters_and_actions_accessible(window, qtbot, language) -> None:
    from kusamushiri.i18n import set_language

    set_language(language)
    try:
        view = XDeleterWindow()
        view.resize(1440, 960)
        _show_and_activate(view)
        assert not hasattr(view, "main_tabs")
        assert view.collect_button.isVisible()
        assert view.delete_button.isVisible()
        assert not view.ops_dialog.isVisible()
        view.include_keywords_input.setText("keep this filter")
        assert view.details_summary_label.isVisible()
        view.delete_interval_input.setValue(7.5)
        view.resize(980, 640)
        QApplication.processEvents()
        assert view.width() == 980
        assert view.settings_scroll.horizontalScrollBar().maximum() == 0
        details_group = view.details_container.parentWidget()
        details_group.setChecked(True)
        QApplication.processEvents()
        assert view.settings_scroll.horizontalScrollBar().maximum() == 0
        details_group.setChecked(False)
        QApplication.processEvents()
        view.settings_scroll.ensureWidgetVisible(view.collect_button)
        QApplication.processEvents()
        assert view.rect().contains(view.collect_button.mapTo(view, view.collect_button.rect().bottomRight()))
        view.display_posts([_sample()])
        QApplication.processEvents()
        assert view.delete_button.isVisible()
        assert view.table.height() >= 140
        for button in (view.select_all_button, view.export_posts_button, view.retry_settings_button):
            assert button.width() >= button.sizeHint().width()
        view.retry_settings_button.click()
        QApplication.processEvents()
        assert view.ops_dialog.isVisible()
        assert view.retry_settings_widget.isVisible()
        view.ops_dialog.hide()
        assert view.include_keywords_input.text() == "keep this filter"
        assert view.delete_interval_input.value() == 7.5
        view._auto_save_timer.stop()
        view.hide()
    finally:
        set_language(None)


def test_export_following_requires_login_and_emits_request(window, qtbot, monkeypatch, tmp_path) -> None:
    assert not window.export_following_button.isEnabled()
    window.on_login_checked(True, "alice")
    assert window.export_following_button.isEnabled()

    emitted: list[object] = []
    window.export_following_requested.connect(emitted.append)
    chosen = tmp_path / "list"
    monkeypatch.setattr(
        "kusamushiri.gui.QFileDialog.getSaveFileName",
        lambda *args: (str(chosen), "CSV (*.csv)"),
    )
    window.export_following_button.click()

    assert len(emitted) == 1
    assert emitted[0].username == "alice"
    assert emitted[0].output_path == tmp_path / "list.csv"
    assert not window.export_following_button.isEnabled()

    monkeypatch.setattr("kusamushiri.gui.QMessageBox.information", lambda *args: None)
    window.on_following_export_finished(str(tmp_path / "list.csv"), 3)
    assert window.export_following_button.isEnabled()
    assert "3 件" in window.status_label.text()


def test_export_following_cancelled_dialog_emits_nothing(window, qtbot, monkeypatch) -> None:
    window.on_login_checked(True, "alice")
    emitted: list[object] = []
    window.export_following_requested.connect(emitted.append)
    monkeypatch.setattr("kusamushiri.gui.QFileDialog.getSaveFileName", lambda *args: ("", ""))

    window.export_following_button.click()

    assert emitted == []
    assert window.export_following_button.isEnabled()


def test_collect_request_carries_keywords_and_they_persist(window: XDeleterWindow, qtbot) -> None:
    emitted_requests: list[object] = []
    window._commit_typed_account(load_settings=False)
    window.username_input.setText("test_user")
    window.on_login_checked(True, "test_user")
    window.collect_requested.connect(emitted_requests.append)
    window.include_keywords_input.setText("懸賞、キャンペーン")
    window.exclude_keywords_input.setText(" 大事 ")

    window._handle_collect()

    assert len(emitted_requests) == 1
    request = emitted_requests[0]
    assert request.include_keywords == ("懸賞", "キャンペーン")
    assert request.exclude_keywords == ("大事",)
    assert "含む: 懸賞, キャンペーン" in window.filter_summary.text()
    assert "除外: 大事" in window.filter_summary.text()

    window.include_keywords_input.clear()
    window.exclude_keywords_input.clear()
    window._load_account_settings(window._current_account)
    assert window.include_keywords_input.text() == "懸賞、キャンペーン"
    assert window.exclude_keywords_input.text() == "大事"


def test_export_posts_saves_only_checked_rows(window, qtbot, monkeypatch, tmp_path) -> None:
    assert not window.export_posts_button.isEnabled()
    window.display_posts([_sample(), _sample(id="2", url="https://x.com/user/status/2", text="second")])
    assert window.export_posts_button.isEnabled()
    item = window.table.item(0, 0)
    assert item is not None
    item.setCheckState(Qt.CheckState.Unchecked)

    chosen = tmp_path / "backup"
    monkeypatch.setattr(
        "kusamushiri.gui.QFileDialog.getSaveFileName",
        lambda *args: (str(chosen), "JSON (*.json)"),
    )
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.information", lambda *args: None)
    window.export_posts_button.click()

    saved = tmp_path / "backup.csv"
    assert saved.exists()
    text = saved.read_text(encoding="utf-8-sig")
    assert "second" in text
    assert "hello" not in text
    assert "1 件" in window.status_label.text()


def test_export_posts_cancelled_dialog_writes_nothing(window, qtbot, monkeypatch, tmp_path) -> None:
    window.display_posts([_sample()])
    monkeypatch.setattr("kusamushiri.gui.QFileDialog.getSaveFileName", lambda *args: ("", ""))

    window.export_posts_button.click()

    assert list(tmp_path.glob("*.csv")) == []


def _write_archive(folder: Path) -> None:
    data = folder / "data"
    data.mkdir(parents=True)
    tweets = [
        {"tweet": {"id_str": "10", "created_at": "Wed Oct 10 20:19:24 +0000 2018", "full_text": "old post",
                   "favorite_count": "2", "retweet_count": "0"}},
        {"tweet": {"id_str": "11", "created_at": "Thu Oct 11 20:19:24 +0000 2018", "full_text": "RT @bob: hi",
                   "favorite_count": "0", "retweet_count": "0"}},
        {"tweet": {"id_str": "12", "created_at": "Fri Oct 12 20:19:24 +0000 2018", "full_text": "keep me",
                   "favorite_count": "0", "retweet_count": "0"}},
    ]
    (data / "tweets.js").write_text("window.YTD.tweets.part0 = " + json.dumps(tweets), encoding="utf-8")


def test_import_archive_filters_and_skips_reposts(window, qtbot, monkeypatch, tmp_path) -> None:
    _write_archive(tmp_path)
    window.username_input.setText("alice")
    window.exclude_keywords_input.setText("keep")
    window.min_replies_input.setValue(5)
    monkeypatch.setattr(
        "kusamushiri.gui.QFileDialog.getOpenFileName",
        lambda *args: (str(tmp_path / "data" / "tweets.js"), ""),
    )
    assert window.import_archive_button.isEnabled()

    with qtbot.waitSignal(window.archive_loaded):
        window.import_archive_button.click()

    assert window.table.rowCount() == 1
    url_item = window.table.item(0, 2)
    assert url_item is not None
    assert url_item.text() == "https://x.com/alice/status/10"
    assert "リポスト 1 件" in window.status_label.text()


def test_import_archive_skips_posts_deleted_earlier(window, qtbot, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda *a, **kw: None)
    _write_archive(tmp_path)
    window.username_input.setText("alice")
    monkeypatch.setattr(
        "kusamushiri.gui.QFileDialog.getOpenFileName",
        lambda *args: (str(tmp_path / "data" / "tweets.js"), ""),
    )
    with qtbot.waitSignal(window.archive_loaded):
        window.import_archive_button.click()
    assert window.table.rowCount() == 2

    window.on_delete_done([
        PostActionResult(
            target=PostActionTarget(url="https://x.com/alice/status/12", kind="post"),
            action_label="削除",
            success=True,
            error_message=None,
        ),
    ])
    with qtbot.waitSignal(window.archive_loaded):
        window.import_archive_button.click()

    assert window.table.rowCount() == 1
    assert window.table.item(0, 2).text() == "https://x.com/alice/status/10"
    assert "削除済み 1 件" in window.status_label.text()


def test_import_archive_reports_unreadable_archive(window, qtbot, monkeypatch, tmp_path) -> None:
    window.username_input.setText("alice")
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    monkeypatch.setattr("kusamushiri.gui.QFileDialog.getOpenFileName", lambda *args: (str(broken), ""))
    warnings: list[object] = []
    monkeypatch.setattr("kusamushiri.gui.QMessageBox.warning", lambda *args: warnings.append(args))

    with qtbot.waitSignal(window.archive_failed):
        window.import_archive_button.click()

    assert len(warnings) == 1
    assert window.table.rowCount() == 0
    assert window.import_archive_button.isEnabled()


def test_import_archive_oldest_first(window, qtbot, monkeypatch, tmp_path) -> None:
    _write_archive(tmp_path)
    window.username_input.setText("alice")
    window.max_posts_input.setValue(1)
    window.archive_oldest_first_checkbox.setChecked(True)
    monkeypatch.setattr(
        "kusamushiri.gui.QFileDialog.getOpenFileName",
        lambda *args: (str(tmp_path / "data" / "tweets.js"), ""),
    )

    with qtbot.waitSignal(window.archive_loaded):
        window.import_archive_button.click()

    assert window.table.rowCount() == 1
    assert window.table.item(0, 2).text() == "https://x.com/alice/status/10"

    window.max_posts_input.setValue(5)
    with qtbot.waitSignal(window.archive_loaded):
        window.import_archive_button.click()

    assert [window.table.item(row, 2).text() for row in range(window.table.rowCount())] == [
        "https://x.com/alice/status/10",
        "https://x.com/alice/status/12",
    ]
    assert [target.url for target in window.table_manager.selected_targets()][:2] == [
        "https://x.com/alice/status/10",
        "https://x.com/alice/status/12",
    ]
def test_likes_option_collects_from_profile_and_disables_mode(window: XDeleterWindow, qtbot) -> None:
    emitted_requests: list[object] = []
    window._commit_typed_account(load_settings=False)
    window.username_input.setText("test_user")
    window.on_login_checked(True, "test_user")
    window.collect_requested.connect(emitted_requests.append)
    window._set_combo_current_data(window.mode_combo, "search")
    window._set_combo_current_data(window.post_kind_combo, "likes")

    assert not window.mode_combo.isEnabled()
    window._handle_collect()

    assert len(emitted_requests) == 1
    request = emitted_requests[0]
    assert isinstance(request, CollectRequest)
    assert (request.post_kind_filter, request.search_mode) == ("likes", "profile")
    assert "種別: いいね" in window.filter_summary.text()

    window._set_combo_current_data(window.post_kind_combo, "posts")
    assert window.mode_combo.isEnabled()


def test_liked_posts_show_kind_and_unlike_summary(
    window: XDeleterWindow,
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    questions: list[str] = []
    emitted_requests: list[ExecuteActionsRequest] = []
    window.username_input.setText("user")
    window.on_login_checked(True, "user")
    window.display_posts([
        _sample(url="https://x.com/someone/status/42", author_username="someone", kind="like"),
        _sample(id="43", url="https://x.com/other/status/43", author_username="other", kind="like"),
    ])
    window.delete_requested.connect(emitted_requests.append)

    def answer(_parent, _title, text, *args, **kwargs):
        questions.append(text)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", answer)

    window._handle_delete()

    assert window.table.item(0, 4).text() == "いいね済み"
    assert len(questions) == 1
    assert "いいね取り消し 2 件" in questions[0]
    assert "ポスト削除" not in questions[0]
    assert emitted_requests[0].targets == [
        PostActionTarget(url="https://x.com/someone/status/42", kind="like"),
        PostActionTarget(url="https://x.com/other/status/43", kind="like"),
    ]

    remove_successful_rows(
        window.table,
        [PostActionResult(emitted_requests[0].targets[0], "いいね取り消し", True, None)],
    )
    assert window.table.rowCount() == 1
def _follows() -> list[FollowRecord]:
    return [
        FollowRecord("mutual", "Mutual", "https://x.com/mutual", True),
        FollowRecord("one_way", "One way", "https://x.com/one_way", False),
        FollowRecord("quiet", "Quiet", "https://x.com/quiet", False),
    ]


def _open_follow_dialog(window: XDeleterWindow) -> FollowListDialog:
    window.on_login_checked(True, "alice")
    window.on_following_collected("alice", _follows(), False)
    dialog = window.follow_dialog
    assert dialog is not None
    return dialog


def _usernames(records: list[FollowRecord]) -> list[str]:
    return [record.username for record in records]


def test_manage_following_requires_login_and_emits_username(window, qtbot) -> None:
    assert not window.manage_following_button.isEnabled()
    window.on_login_checked(True, "alice")
    emitted: list[str] = []
    window.collect_following_requested.connect(emitted.append)

    window.manage_following_button.click()

    assert emitted == ["alice"]
    assert not window.manage_following_button.isEnabled()


def test_follow_dialog_hides_mutuals_and_starts_unchecked(window, qtbot) -> None:
    dialog = _open_follow_dialog(window)
    try:
        assert dialog.selected_records() == []
        dialog.toggle_all()
        assert _usernames(dialog.selected_records()) == ["one_way", "quiet"]

        dialog.hide_mutual_checkbox.setChecked(False)
        dialog.toggle_all()
        assert len(dialog.selected_records()) == 3
        dialog.hide_mutual_checkbox.setChecked(True)
        assert _usernames(dialog.selected_records()) == ["one_way", "quiet"]
    finally:
        dialog.close()


def test_unfollow_confirmation_emits_only_checked_rows(window, qtbot, monkeypatch) -> None:
    dialog = _open_follow_dialog(window)
    emitted: list[UnfollowRequest] = []
    window.unfollow_requested.connect(emitted.append)
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", lambda *a, **kw: answers.pop(0))
    try:
        dialog.toggle_all()
        quiet_row = next(row for row in range(dialog.table.rowCount()) if dialog._record(row).username == "quiet")
        dialog.table.item(quiet_row, 0).setCheckState(Qt.CheckState.Unchecked)
        dialog.unfollow_button.click()
        assert emitted == []

        dialog.unfollow_button.click()
        assert len(emitted) == 1
        assert _usernames(emitted[0].targets) == ["one_way"]
        assert emitted[0].interval_seconds == 10.0
        assert not dialog.unfollow_button.isEnabled()
    finally:
        dialog.close()


def test_unfollow_rechecks_account_match(window, qtbot, monkeypatch) -> None:
    dialog = _open_follow_dialog(window)
    window._last_logged_in_username = "someone_else"
    emitted: list[UnfollowRequest] = []
    window.unfollow_requested.connect(emitted.append)
    titles: list[str] = []

    def answer(_parent, title, *_args, **_kwargs):
        titles.append(title)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", answer)
    try:
        dialog.toggle_all()
        dialog.unfollow_button.click()
        assert emitted == []
        assert titles == ["アカウント不一致"]
    finally:
        dialog.close()


def test_unfollow_done_removes_successes_and_cache_without_offering_unsafe_retry(window, qtbot, monkeypatch) -> None:
    dialog = _open_follow_dialog(window)
    records = _follows()
    window._requested_unfollow_count = 2
    store = window._last_post_store()
    store.record([
        LastPostResult("ONE_WAY", "2026-10-01T00:00:00+00:00"),
        LastPostResult("quiet", "2026-10-01T00:00:00+00:00"),
    ])
    dialogs: list[QMessageBox] = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.exec", lambda box: dialogs.append(box))
    try:
        window.on_unfollow_done([
            UnfollowResult(records[1], True),
            UnfollowResult(records[2], False, "rate limited"),
        ])
        remaining = {dialog._record(row).username for row in range(dialog.table.rowCount())}
        assert remaining == {"mutual", "quiet"}
        assert set(store.load()) == {"quiet"}
        assert "1 / 2" in window.status_label.text()
        assert len(dialogs) == 1
        assert all("再試行" not in button.text() for button in dialogs[0].buttons())
        assert "@quiet" in dialogs[0].detailedText()
    finally:
        dialog.close()


def test_unfollow_cache_failure_keeps_successful_row_removed(window, qtbot, monkeypatch) -> None:
    dialog = _open_follow_dialog(window)
    warnings: list[str] = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", lambda _parent, _title, text: warnings.append(text))
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda *_args: None)

    def fail_remove(_store, _usernames):
        raise OSError("read only")

    monkeypatch.setattr(LastPostStore, "remove", fail_remove)
    try:
        window.on_unfollow_done([UnfollowResult(_follows()[1], True)])
        assert {dialog._record(row).username for row in range(dialog.table.rowCount())} == {"mutual", "quiet"}
        assert warnings == ["最終ポスト日の記録を削除できませんでした: read only"]
    finally:
        dialog.close()


def test_follow_dialog_save_writes_checked_rows(window, qtbot, monkeypatch, tmp_path) -> None:
    dialog = _open_follow_dialog(window)
    monkeypatch.setattr(
        "kusamushiri.gui_table.QFileDialog.getSaveFileName", lambda *args: (str(tmp_path / "picked"), "")
    )
    monkeypatch.setattr("kusamushiri.gui_follows.QMessageBox.information", lambda *args: None)
    try:
        dialog.toggle_all()
        dialog.save_button.click()
        text = (tmp_path / "picked.csv").read_text(encoding="utf-8-sig")
        assert "one_way" in text and "quiet" in text and "mutual" not in text
    finally:
        dialog.close()


def _row_of(dialog: FollowListDialog, username: str) -> int:
    return next(row for row in range(dialog.table.rowCount()) if dialog._record(row).username == username)


def _visible_order(dialog: FollowListDialog) -> list[str]:
    return [dialog._record(row).username for row in range(dialog.table.rowCount()) if not dialog.table.isRowHidden(row)]


def test_follow_dialog_shows_stored_last_posts_and_sorts_chronologically(window, qtbot) -> None:
    LastPostStore.for_account(window._current_account).record([
        LastPostResult("ONE_WAY", "2026-10-01T09:30:00+00:00", last_post_at="2026-09-30T08:00:00+00:00"),
        LastPostResult("quiet", "2026-10-02T09:30:00+00:00", note="These posts are protected"),
    ])
    dialog = _open_follow_dialog(window)
    try:
        dialog.hide_mutual_checkbox.setChecked(False)
        headers = [dialog.table.horizontalHeaderItem(column).text() for column in (LAST_POST_COLUMN, CHECKED_AT_COLUMN)]
        assert headers == ["最終ポスト", "取得日"]
        one_way = _row_of(dialog, "one_way")
        assert dialog.table.item(one_way, LAST_POST_COLUMN).text() == "2026-09-30"
        assert len(dialog.table.item(one_way, CHECKED_AT_COLUMN).text()) == len("2026-10-01 09:30")
        quiet = _row_of(dialog, "quiet")
        assert dialog.table.item(quiet, LAST_POST_COLUMN).text() == "不明"
        assert dialog.table.item(quiet, LAST_POST_COLUMN).toolTip() == "These posts are protected"
        assert dialog.table.item(_row_of(dialog, "mutual"), LAST_POST_COLUMN).text() == ""

        # Text order would put "不明" after the date; chronological order puts unknown first.
        dialog.table.sortByColumn(LAST_POST_COLUMN, Qt.SortOrder.AscendingOrder)
        assert _visible_order(dialog) == ["mutual", "quiet", "one_way"]
        dialog.table.sortByColumn(CHECKED_AT_COLUMN, Qt.SortOrder.DescendingOrder)
        assert _visible_order(dialog) == ["quiet", "one_way", "mutual"]
    finally:
        dialog.close()


def test_fetch_last_posts_emits_only_checked_rows(window, qtbot) -> None:
    dialog = _open_follow_dialog(window)
    emitted: list[FetchLastPostsRequest] = []
    window.fetch_last_posts_requested.connect(emitted.append)
    try:
        dialog.interval_input.setValue(3)
        dialog.table.item(_row_of(dialog, "quiet"), 0).setCheckState(Qt.CheckState.Checked)
        dialog.last_posts_button.click()
        assert len(emitted) == 1
        assert _usernames(emitted[0].targets) == ["quiet"]
        assert emitted[0].interval_seconds == 3
        assert not dialog.last_posts_button.isEnabled()
    finally:
        dialog.close()


def test_fetch_last_posts_without_checked_rows_emits_nothing(window, qtbot, monkeypatch) -> None:
    dialog = _open_follow_dialog(window)
    emitted: list[FetchLastPostsRequest] = []
    window.fetch_last_posts_requested.connect(emitted.append)
    shown: list[str] = []
    monkeypatch.setattr(
        "kusamushiri.gui_follows.QMessageBox.information", lambda _parent, _title, text: shown.append(text)
    )
    try:
        dialog.last_posts_button.click()
        assert emitted == []
        assert shown == ["最終ポスト日を取得するアカウントが選択されていません。"]
    finally:
        dialog.close()


def test_last_posts_done_updates_rows_and_survives_recollecting(window, qtbot, monkeypatch) -> None:
    dialog = _open_follow_dialog(window)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.exec", lambda box: 0)
    try:
        dialog.table.sortByColumn(LAST_POST_COLUMN, Qt.SortOrder.AscendingOrder)
        window._requested_last_post_count = 2
        window.on_last_posts_done([
            LastPostResult("quiet", "2026-10-01T09:30:00+00:00", last_post_at="2026-09-30T08:00:00+00:00"),
            LastPostResult("one_way", "2026-10-01T09:31:00+00:00", error_message="timeline did not load"),
        ])
        assert "1 / 2" in window.status_label.text()
        assert dialog.table.item(_row_of(dialog, "quiet"), LAST_POST_COLUMN).text() == "2026-09-30"
        assert dialog.table.item(_row_of(dialog, "one_way"), LAST_POST_COLUMN).text() == ""
        assert _visible_order(dialog) == ["one_way", "quiet"]

        window.on_following_collected("alice", _follows(), False)
        assert dialog.table.item(_row_of(dialog, "quiet"), LAST_POST_COLUMN).text() == "2026-09-30"
        dialog.table.item(_row_of(dialog, "quiet"), 0).setCheckState(Qt.CheckState.Checked)
        assert [(record.last_post_at, record.checked_at) for record in dialog.selected_records()] == [
            ("2026-09-30T08:00:00+00:00", "2026-10-01T09:30:00+00:00")
        ]
    finally:
        dialog.close()



def test_gui_cooldown_controls_match_policy_and_request(window):
    policy = window._action_retry_policy()
    assert (policy.max_cooldowns, policy.cooldown_delay_seconds, policy.rate_limit_interval_seconds) == (3, 120, 5)
    window.action_max_cooldowns_input.setValue(2)
    window.action_cooldown_delay_seconds_input.setValue(300)
    window.action_rate_limit_interval_seconds_input.setValue(7)
    policy = window._action_retry_policy()
    assert (policy.max_cooldowns, policy.cooldown_delay_seconds, policy.rate_limit_interval_seconds) == (2, 300, 7)


def test_gui_wait_controls_accept_and_preserve_zero(window):
    fields = ("action_retry_delay_seconds_input", "action_retry_max_delay_seconds_input",
              "action_retry_max_wait_seconds_input", "action_batch_pause_seconds_input",
              "action_cooldown_delay_seconds_input", "action_rate_limit_interval_seconds_input")
    for field in fields:
        control = getattr(window, field)
        assert control.minimum() == 0 and control.toolTip()
        control.setValue(0)
    policy = window._action_retry_policy()
    policy.validate()
    assert policy.initial_delay_seconds == policy.max_delay_seconds == policy.max_wait_seconds == 0
    assert policy.batch_pause_seconds == policy.cooldown_delay_seconds == policy.rate_limit_interval_seconds == 0


def test_ambiguous_result_never_becomes_a_retry_request(window):
    received = []
    window.delete_requested.connect(received.append)
    window._login_verified = True
    window._last_logged_in_username = "user"
    window._retry_failed([PostActionResult(PostActionTarget("https://x.com/user/status/1", "post"),
                                         "delete", False, "unknown", "ambiguous")])
    assert not received


@pytest.mark.parametrize("approve", [True, False])
def test_current_post_entry_needs_no_table_or_collection(window, monkeypatch, approve):
    received, prompts, other = [], [], []
    window.username_input.setText("user")
    window._browser_running = True
    window.on_login_checked(True, "user")
    window.target_read_url_input.setText("https://x.com/user/status/42")
    window.delete_requested.connect(received.append)
    window.menu_diagnostic_requested.connect(lambda _: other.append("menu"))

    def confirm(*args):
        prompts.append(args[2])
        return QMessageBox.StandardButton.Yes if approve else QMessageBox.StandardButton.No

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", confirm)
    assert window.table.rowCount() == 0 and window.current_post_action_button.isEnabled()
    window.current_post_action_button.click()
    assert len(received) == int(approve) and not other
    assert "https://x.com/user/status/42" in prompts[0]
    if approve:
        assert received[0].targets == [PostActionTarget("https://x.com/user/status/42", "post")]
        assert received[0].expected_viewer == "user" and received[0].current_view_only


def test_menu_diagnostic_gui_dispatches_only_dedicated_command_and_shows_closed_details(window, monkeypatch):
    from kusamushiri.menu_diagnostic import MenuDiagnosticResult

    requests, other, details = [], [], []
    window._browser_running = True
    window.on_login_checked(True, "author")
    window.target_read_url_input.setText("https://x.com/author/status/123")
    window.menu_diagnostic_requested.connect(requests.append)
    window.delete_requested.connect(lambda _: other.append("delete"))
    window.menu_diagnostic_button.click()
    assert requests == [TargetReadRequest("https://x.com/author/status/123", "author")]
    assert not other and window._busy and not window.menu_diagnostic_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: details.append(self.detailedText()))
    window.on_menu_diagnosed(MenuDiagnosticResult("read_failed", "caret", True))
    fields = json.loads(details[0])
    assert fields["caret_click_attempted"] and not fields["delete_requested"] and not fields["journal_used"]
    assert not window._busy
    window.on_menu_diagnosed(MenuDiagnosticResult("PRIVATE_CANARY"))
    assert "PRIVATE" not in details[-1] and "read_failed" in details[-1]


def test_menu_diagnostic_stop_keeps_caret_attempt_and_discards_snapshot(window, monkeypatch):
    from kusamushiri.menu_diagnostic import MenuDiagnosticResult

    details = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: details.append(self.detailedText()))
    snapshot = {"dropdown_total": 1, "dropdown_visible": 1, "menuitem_total": 0, "union_visible": 0,
                "dialog_visible": 0, "selector_counts": [0]*4, "truncated": False, "stable": True, "rows": []}
    window._stop_pending = True
    window.on_menu_diagnosed(MenuDiagnosticResult("captured", "complete", True, snapshot))
    fields = json.loads(details[0])
    assert fields["reason"] == "cancelled_or_stale" and fields["caret_click_attempted"]
    assert fields["stage"] == "complete" and fields["snapshot"] is None and window._busy


def test_passive_menu_gui_stop_retains_existing_mode_without_caret_attempt(window, monkeypatch):
    from kusamushiri.menu_diagnostic import MenuDiagnosticResult

    details = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: details.append(self.detailedText()))
    snapshot = {"dropdown_total": 1, "dropdown_visible": 1, "menuitem_total": 0, "union_visible": 0,
                "dialog_visible": 0, "selector_counts": [0]*4, "truncated": False, "stable": True, "rows": []}
    window._stop_pending = True
    window.on_menu_diagnosed(MenuDiagnosticResult("captured", "complete", False, snapshot, "existing_overlay_read_only"))
    fields = json.loads(details[0])
    assert fields["reason"] == "cancelled_or_stale" and not fields["caret_click_attempted"]
    assert fields["inspection_mode"] == "existing_overlay_read_only" and fields["snapshot"] is None


@pytest.mark.parametrize("updates_enabled", [True, False])
def test_remove_successful_rows_batches_repaints_and_restores_state(window, monkeypatch, updates_enabled) -> None:
    window.display_posts([_sample()])
    window.table.setUpdatesEnabled(updates_enabled)
    original_remove = window.table.removeRow
    painting: list[bool] = []

    def remove(row):
        painting.append(window.table.updatesEnabled())
        original_remove(row)

    monkeypatch.setattr(window.table, "removeRow", remove)
    remove_successful_rows(window.table, [
        PostActionResult(PostActionTarget("https://x.com/user/status/1", "post"), "削除", True, None),
    ])
    assert painting == [False]
    assert window.table.updatesEnabled() is updates_enabled


@pytest.mark.parametrize("failure_kind", ["permanent", "auth", "ambiguous", "blocked"])
def test_completion_does_not_recommend_retry_for_held_failures(window, monkeypatch, failure_kind) -> None:
    dialogs: list[QMessageBox] = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.exec", lambda box: dialogs.append(box))
    window.on_delete_done([
        PostActionResult(PostActionTarget("https://x.com/user/status/1", "post"), "削除", False,
                         "held", failure_kind),
    ])
    assert len(dialogs) == 1
    assert all("再試行" not in button.text() for button in dialogs[0].buttons())
    assert "再試行" not in dialogs[0].informativeText()


def test_format_failures_handles_follow_and_last_post_results() -> None:
    record = _follows()[1]
    assert format_failures([UnfollowResult(record, False, "failed")]) == "@one_way https://x.com/one_way\n  failed"
    assert format_failures([LastPostResult("quiet", "now", error_message="failed")]) == "@quiet\n  failed"


def test_completion_retry_submits_only_retryable_failures(window, monkeypatch) -> None:
    window._login_verified = True
    window._last_logged_in_username = "user"
    window.username_input.setText("user")
    requests: list[ExecuteActionsRequest] = []
    window.delete_requested.connect(requests.append)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.exec", lambda box: 0)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.clickedButton", lambda box: box.buttons()[0])
    retryable = PostActionResult(PostActionTarget("https://x.com/user/status/1", "post"), "削除", False,
                                 "temporary", "retryable")
    held = PostActionResult(PostActionTarget("https://x.com/user/status/2", "post"), "削除", False,
                           "unknown", "ambiguous")
    window.on_delete_done([retryable, held])
    assert len(requests) == 1
    assert requests[0].targets == [retryable.target]
    assert requests[0].resume is True


def test_remove_successful_rows_restores_updates_when_removal_fails(window, monkeypatch) -> None:
    window.display_posts([_sample()])

    def fail_remove(_row):
        raise RuntimeError("remove failed")

    monkeypatch.setattr(window.table, "removeRow", fail_remove)
    with pytest.raises(RuntimeError, match="remove failed"):
        remove_successful_rows(window.table, [
            PostActionResult(PostActionTarget("https://x.com/user/status/1", "post"), "削除", True, None),
        ])
    assert window.table.updatesEnabled() is True


def test_gui_older_than_days_uses_the_cli_cutoff(window) -> None:
    from datetime import date, timedelta

    window.username_input.setText("alice")
    window.older_than_checkbox.setChecked(True)
    window.older_than_days_input.setValue(30)
    request = window._build_collect_request()
    assert request is not None
    # CLI --older-than 30 excludes the day exactly 30 days ago.
    assert request.until_date == date.today() - timedelta(days=31)


def test_gui_older_than_combines_with_absolute_until_as_the_earlier_bound(window) -> None:
    from datetime import date, timedelta

    window.username_input.setText("alice")
    window.older_than_checkbox.setChecked(True)
    window.older_than_days_input.setValue(30)
    window.until_date_checkbox.setChecked(True)
    from PySide6.QtCore import QDate

    recent = date.today() - timedelta(days=10)
    window.until_date_input.setDate(QDate(recent.year, recent.month, recent.day))
    request = window._build_collect_request()
    assert request is not None
    # The relative cutoff (today - 31) is earlier here, so it wins.
    assert request.until_date == date.today() - timedelta(days=31)
    older = date.today() - timedelta(days=60)
    window.until_date_input.setDate(QDate(older.year, older.month, older.day))
    request = window._build_collect_request()
    assert request is not None
    assert request.until_date == older


def test_gui_older_than_survives_a_settings_round_trip(window) -> None:
    window.older_than_checkbox.setChecked(True)
    window.older_than_days_input.setValue(45)
    window._save_settings()
    window.older_than_checkbox.setChecked(False)
    window.older_than_days_input.setValue(7)
    window._load_account_settings(window._current_account)
    assert window.older_than_checkbox.isChecked()
    assert window.older_than_days_input.value() == 45


def test_recipe_import_preserves_settings_and_requires_manual_execution(window, tmp_path, monkeypatch):
    from kusamushiri.recipe import load_recipe

    path = tmp_path / "kusamushiri-work.toml"
    content = '''profile = "work"
headless = true
output_dir = "exports"
[collect]
user = "tester"
mode = "search"
kind = "reposts"
media = "with_media"
max_posts = 1500
older_than_days = 30
include = ["hello", "world"]
exclude = ["keep"]
min_likes = 2
min_replies = 3
replies_only = true
[delete]
confirm = false
interval = 4.125
wait_limit_mode = "total"
ancillary_rate_limit_mode = "isolate-known"
traffic_policy = "enforce"
interval_jitter = 0.75
max_retries = 2
retry_delay = 45
retry_max_delay = 600
retry_max_wait = 1200
batch_size = 10
batch_pause = 90
max_cooldowns = 4
cooldown_delay = 100
rate_limit_interval = 8
'''
    path.write_text(content)
    recipe = load_recipe(path)
    starts, collects, deletes = [], [], []
    window.start_browser_requested.connect(starts.append)
    window.collect_requested.connect(collects.append)
    window.delete_requested.connect(deletes.append)
    window.display_posts([_sample()])
    window._apply_recipe(recipe)
    assert starts == collects == deletes == []
    assert window.table.rowCount() == 0
    assert window._current_account == "work"
    assert window._action_retry_policy() == recipe.delete.retry_policy
    assert window.delete_interval_input.value() == 4.125
    assert window.output_dir_input.text() == str(tmp_path / "exports")
    assert window.older_than_checkbox.isChecked()
    assert window.older_than_days_input.value() == 30
    assert not window.until_date_checkbox.isChecked()
    window._load_account_settings("work")
    assert window._action_retry_policy() == recipe.delete.retry_policy
    assert window.output_dir_input.text() == str(tmp_path / "exports")
    window.on_login_checked(True, "tester")
    window._handle_collect()
    assert collects == [recipe.collect.to_request("tester")]
    window.display_posts([_sample(), _sample(id="2", url="https://x.com/tester/status/2")])
    window.set_busy(False)
    confirmations = []

    def confirm(*args):
        confirmations.append(args)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", confirm)
    window._handle_delete()
    assert len(confirmations) == 1
    assert confirmations[0][-1] == QMessageBox.StandardButton.No
    assert len(deletes) == 1
    assert deletes[0].retry_policy == recipe.delete.retry_policy
    assert deletes[0].interval_seconds == 4.125
    assert path.read_text() == content


@pytest.mark.parametrize("data", [
    {"collect": {"max_posts": 2_147_483_648}},
    {"delete": {"interval": 1.0000000000001}},
    {"collect": {"include": ["a,b"]}},
    {"collect": {"since": "2026-02-01", "until": "2026-01-01"}},
])
def test_recipe_import_rejects_unrepresentable_values_without_partial_changes(window, tmp_path, data):
    from kusamushiri.recipe import parse_recipe

    window.username_input.setText("original")
    window.display_posts([_sample()])
    window._save_settings()
    previous = window._settings_manager.load_account_settings(window._current_account)
    profile = window._current_account
    data = {"profile": "other", **data}
    with pytest.raises(ValueError):
        window._apply_recipe(parse_recipe(data, tmp_path / "bad.toml"))
    assert window._current_account == profile
    assert window.username_input.text() == "original"
    assert window.table.rowCount() == 1
    assert window._settings_manager.load_account_settings(profile) == previous


@pytest.mark.parametrize("busy,running", [(True, False), (False, True)])
def test_recipe_import_refuses_active_session(window, tmp_path, busy, running):
    from kusamushiri.recipe import Recipe, RecipeError

    window._browser_running = running
    window.set_busy(busy)
    assert not window.load_recipe_button.isEnabled()
    with pytest.raises(RecipeError):
        window._apply_recipe(Recipe(tmp_path / "recipe.toml"))


def test_collection_only_recipe_disables_delete_and_archive_uses_resolved_path(window, tmp_path, monkeypatch):
    from kusamushiri.recipe import parse_recipe

    recipe = parse_recipe({"archive": "data/archive.zip", "collect": {"user": "tester", "order": "oldest"}}, tmp_path / "recipe.toml")
    window._apply_recipe(recipe)
    assert window.archive_path_input.text() == str(tmp_path / "data/archive.zip")
    assert window.archive_oldest_first_checkbox.isChecked()
    calls = []
    monkeypatch.setattr(window, "_handle_import_archive", lambda **kw: calls.append(kw))
    window._handle_collect()
    assert calls == [{"use_saved_path": True}]
    window.on_login_checked(True, "tester")
    window.display_posts([_sample()])
    deletes = []
    window.delete_requested.connect(deletes.append)
    window._handle_delete()
    assert not window.delete_button.isEnabled()
    assert deletes == []
    window._load_account_settings(window._current_account)
    assert not window.action_enabled_checkbox.isChecked()
    assert window.archive_path_input.text() == str(tmp_path / "data/archive.zip")


def test_recipe_dialog_invalid_file_and_cancel_leave_inputs_unchanged(window, tmp_path, monkeypatch):
    path = tmp_path / "bad.toml"
    path.write_text("[broken")
    errors = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", lambda *args: errors.append(args[2]))
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileName", lambda *args: (str(path), ""))
    window.username_input.setText("before")
    window._handle_load_recipe()
    assert len(errors) == 1
    assert window.username_input.text() == "before"
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileName", lambda *args: ("", ""))
    window._handle_load_recipe()
    assert len(errors) == 1
    assert window.username_input.text() == "before"


def test_recipe_archive_collect_passes_saved_path_and_order_without_a_picker(window, tmp_path, monkeypatch):
    from kusamushiri.recipe import parse_recipe

    recipe = parse_recipe({"archive": "archive.zip", "collect": {"user": "tester", "order": "oldest"}}, tmp_path / "recipe.toml")
    window._apply_recipe(recipe)
    launched = []

    class ThreadCapture:
        def __init__(self, **kwargs):
            launched.append(kwargs)

        def start(self):
            pass

    monkeypatch.setattr("kusamushiri.gui.threading.Thread", ThreadCapture)
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileName", lambda *args: pytest.fail("unexpected picker"))
    assert window.collect_button.isEnabled()
    window._handle_collect()
    assert len(launched) == 1
    assert launched[0]["args"][0] == str(tmp_path / "archive.zip")
    assert launched[0]["args"][1] == recipe.collect.to_request("tester")
    assert launched[0]["args"][3] is True
    assert window._busy


def test_recipe_output_folder_is_used_for_manual_save(window, tmp_path, monkeypatch):
    from kusamushiri.recipe import parse_recipe

    window._apply_recipe(parse_recipe({"output_dir": "exports"}, tmp_path / "recipe.toml"))
    window.display_posts([_sample()])
    defaults = []
    monkeypatch.setattr("kusamushiri.gui.save_selected_with_dialog", lambda _parent, path, _count, _write: defaults.append(path))
    window._handle_export_posts()
    assert defaults[0].parent == tmp_path / "exports"
    assert not (tmp_path / "exports").exists()


def test_archive_loader_cancellation_stale_results_and_busy_lock(window, qtbot, monkeypatch, tmp_path) -> None:
    import threading

    from kusamushiri.archive import ArchiveSelection

    _write_archive(tmp_path)
    window.username_input.setText("alice")
    started = threading.Event()
    release = threading.Event()

    def slow_load(path_text, *, fallback_username=None, on_progress=None):
        del path_text, fallback_username
        started.set()
        assert release.wait(3)
        if on_progress is not None:
            on_progress(1, 2)
        return [_sample(id="99", url="https://x.com/alice/status/99")]

    monkeypatch.setattr("kusamushiri.gui.load_archive_posts", slow_load)
    monkeypatch.setattr(
        "kusamushiri.gui.QFileDialog.getOpenFileName",
        lambda *args: (str(tmp_path / "data" / "tweets.js"), ""),
    )
    warnings: list[object] = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", lambda *args: warnings.append(args))

    window.import_archive_button.click()
    assert started.wait(3)
    assert window._archive_loading is True
    assert window._busy is True
    cancel_event = window._archive_cancel
    assert cancel_event is not None

    # An unrelated on_browser_stopped must NOT unlock controls while archive is loading.
    window.on_browser_stopped()
    assert window._busy is True
    assert not window.import_archive_button.isEnabled()

    # Stop Browser bumps generation, sets cancel event, and clears _archive_loading.
    old_gen = window._archive_generation
    window._stop_browser()
    assert window._archive_generation > old_gen
    assert cancel_event.is_set()
    assert window._archive_loading is False
    release.set()

    # Even if stale signals arrive from an older generation, they are ignored.
    stale_selection = ArchiveSelection(posts=[_sample(id="88", url="https://x.com/alice/status/88")], total=1, skipped_reposts=0)
    window._on_archive_progress(old_gen, 1, 2)
    window._on_archive_loaded(old_gen, stale_selection)
    window._on_archive_failed(old_gen, "stale error")
    assert window.table.rowCount() == 0
    assert warnings == []
    assert window._busy is True  # Still waiting for on_browser_stopped.
    window.on_browser_stopped()
    assert window._busy is False


def test_archive_import_aborts_if_account_switch_triggers_stop_and_close_cancels_loader(
    window, monkeypatch, tmp_path
) -> None:
    import threading

    from PySide6.QtGui import QCloseEvent

    window._browser_running = True
    window.account_combo.setCurrentText("other_profile")
    picker_called = []
    monkeypatch.setattr(
        "kusamushiri.gui.QFileDialog.getOpenFileName",
        lambda *args: (picker_called.append(True), ("", ""))[1],
    )
    window._handle_import_archive()
    assert window._stop_pending is True
    assert picker_called == []

    # closeEvent (Yes) cancels an active archive loader, and destroyed signal emits swallow RuntimeError.
    window.on_browser_stopped()
    cancel_event = threading.Event()
    window._archive_cancel = cancel_event
    window._archive_loading = True
    prev_gen = window._archive_generation
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()
    assert cancel_event.is_set()
    assert window._archive_generation > prev_gen

    class DestroyedSignal:
        def emit(self, *_args):
            raise RuntimeError("Signal source has been deleted")

    window._emit_archive_signal(DestroyedSignal(), 1, "boom")


def test_commit_typed_account_loads_existing_profile_and_preserves_new_profile(window, monkeypatch) -> None:
    from kusamushiri.settings import AccountSettings

    window._settings_manager.save_account_settings(
        "work",
        AccountSettings(username="work_user", max_posts=99),
    )
    monkeypatch.setattr(window._settings_manager, "list_accounts", lambda: ["work"])

    window.username_input.setText("default_user")
    window.max_posts_input.setValue(12)

    # Typing an existing profile name (even with different case) loads its settings instead of clobbering it.
    window.account_combo.setCurrentText("WORK")
    assert window._commit_typed_account() == "work"
    assert window._current_account == "work"
    assert window.username_input.text() == "work_user"
    assert window.max_posts_input.value() == 99

    window._save_settings()
    assert window._settings_manager.load_account_settings("default").username == "default_user"
    assert window._settings_manager.load_account_settings("work").username == "work_user"
    assert window._settings_manager.load_account_settings("work").max_posts == 99

    # Typing a brand-new profile name keeps current inputs.
    window.account_combo.setCurrentText("brand_new_profile")
    assert window._commit_typed_account() == "brand_new_profile"
    assert window._current_account == "brand_new_profile"
    assert window.username_input.text() == "work_user"
    assert window.max_posts_input.value() == 99


def test_table_toggle_all_sort_indicator_reset_local_date_and_preview_cap(window, qtbot, monkeypatch) -> None:
    from datetime import date as dt_date

    posts = [
        _sample(id="1", url="https://x.com/user/status/1", text="first", date="2026-01-01T10:00:00Z", likes=10),
        _sample(id="2", url="https://x.com/user/status/2", text="second", date="2026-01-03T10:00:00Z", likes=30),
        _sample(id="3", url="https://x.com/user/status/3", text="third", date="2026-01-02T10:00:00Z", likes=20),
    ]
    window.display_posts(posts)
    window.table.sortByColumn(5, Qt.SortOrder.DescendingOrder)
    assert window.table.horizontalHeader().sortIndicatorSection() == 5
    assert [window.table.item(r, 1).text() for r in range(3)] == ["second", "third", "first"]

    # toggle_all keeps sorting enabled and produces the exact expected checked targets.
    assert window.table.isSortingEnabled() is True
    window._handle_toggle_all()
    assert window.table.isSortingEnabled() is True
    assert window._selected_targets() == []
    qtbot.waitUntil(lambda: window.selection_count.text() == "全 3 件 / 処理対象 0 件")
    window._handle_toggle_all()
    assert window.table.isSortingEnabled() is True
    assert len(window._selected_targets()) == 3
    qtbot.waitUntil(lambda: window.selection_count.text() == "全 3 件 / 処理対象 3 件")

    # Date column sorts chronologically via SortKeyItem and formats using parse_post_date.
    window.table.sortItems(3, Qt.SortOrder.AscendingOrder)
    assert [window.table.item(r, 1).text() for r in range(3)] == ["first", "third", "second"]

    # Reloading resets the header sort indicator so new order is preserved (e.g. oldest-first archive).
    window.display_posts(posts)
    assert window.table.horizontalHeader().sortIndicatorSection() == -1
    assert [window.table.item(r, 1).text() for r in range(3)] == ["first", "second", "third"]

    # Verify local date formatting comes from parsing.parse_post_date.
    monkeypatch.setattr("kusamushiri.gui_table.parse_post_date", lambda _raw: dt_date(2026, 1, 2))
    window.display_posts([_sample(date="2026-01-01T20:00:00Z")])
    assert window.table.item(0, 3).text() == "2026-01-02"

    # Preview caps at 20 rows and uses plain text (never parses HTML).
    many = [
        _sample(
            id=str(i),
            url=f"https://x.com/user/status/{i}",
            text="<b>raw html</b>" if i == 0 else f"post {i}",
        )
        for i in range(25)
    ]
    window.display_posts(many)
    window.table.selectAll()
    preview = window.preview_text.toPlainText()
    assert "<b>raw html</b>" in preview
    assert "post 19" in preview
    assert "post 20" not in preview
    assert preview.endswith("... +5")


def test_apply_recipe_rejects_older_than_days_above_maximum(window, tmp_path) -> None:
    from kusamushiri.recipe import CollectOptions, Recipe, RecipeError

    recipe = Recipe(
        path=tmp_path / "recipe.toml",
        collect=CollectOptions(user="tester", older_than_days=40000),
    )
    window.older_than_days_input.setValue(10)
    with pytest.raises(RecipeError, match="older_than_days"):
        window._apply_recipe(recipe)
    assert window.older_than_days_input.value() == 10


def test_show_login_wait_dialog_respects_stop_pending_and_sets_busy(window, monkeypatch) -> None:
    checks: list[bool] = []
    infos: list[str] = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda _p, title, _t: infos.append(title))
    window.check_login_requested.connect(lambda: checks.append(window._busy))

    window._stop_pending = True
    window.show_login_wait_dialog()
    assert infos == []
    assert checks == []

    window._stop_pending = False
    window.show_login_wait_dialog()
    assert len(infos) == 1
    assert checks == [True]


def test_on_delete_done_incomplete_without_failures_does_not_show_done_dialog(window, monkeypatch) -> None:
    infos: list[str] = []
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda _p, title, _t: infos.append(title))
    window.display_posts([_sample(id=str(i), url=f"https://x.com/user/status/{i}") for i in range(3)])
    window._requested_action_count = 3

    window.on_delete_done([
        PostActionResult(
            target=PostActionTarget(url="https://x.com/user/status/0", kind="post"),
            action_label="ポスト削除",
            success=True,
            error_message=None,
        )
    ])

    assert infos == []
    assert window.status_label.text() == "削除/解除処理を中止: 1 / 3 件成功（2 件未処理）"


def test_single_delete_confirmation_claims_current_view_only_for_current_target(window, monkeypatch) -> None:
    prompts: list[str] = []

    def capture_question(_parent, _title, text, *_args):
        prompts.append(text)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.question", capture_question)
    window._browser_running = True
    window.on_login_checked(True, "user")
    window.display_posts([_sample(url="https://x.com/user/status/42")])

    window._handle_delete()
    assert len(prompts) == 1
    assert "表示中の同じ一投稿" not in prompts[0]

    window.target_read_url_input.setText("https://x.com/user/status/42")
    window._handle_current_post_delete()
    assert len(prompts) == 2
    assert "表示中の同じ一投稿" in prompts[1]
    assert "https://x.com/user/status/42" in prompts[1]
