import json
import threading
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedLayout,
    QTableWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from kusamushiri.archive import ArchiveError, ArchiveSelection, load_archive_posts, select_archive_posts
from kusamushiri.deleted_posts import DeletedPostStore
from kusamushiri.exporting import write_post_list
from kusamushiri.follows import (
    ExportFollowingRequest,
    FollowRecord,
    UnfollowRequest,
    UnfollowResult,
)
from kusamushiri.gui_follows import FollowListDialog, format_failures
from kusamushiri.gui_table import URL_COLUMN_WIDTH, PostTableManager, ask_export_path, save_selected_with_dialog
from kusamushiri.i18n import LANGUAGE_NAMES, get_language, tr, translate
from kusamushiri.last_posts import FetchLastPostsRequest, LastPostEntry, LastPostResult, LastPostStore
from kusamushiri.logger import logger
from kusamushiri.menu_diagnostic import MenuDiagnosticResult
from kusamushiri.models import (
    DEFAULT_ACTION_INTERVAL_SECONDS,
    CollectRequest,
    ExecuteActionsRequest,
    PostActionResult,
    PostActionTarget,
    PostRecord,
    RetryPolicy,
    parse_keywords,
)
from kusamushiri.parsing import USERNAME_PATTERN, extract_post_id
from kusamushiri.paths import DEFAULT_ACCOUNT_NAME, get_account_profile_dir, normalize_account_name
from kusamushiri.recipe import Recipe, RecipeError, load_recipe
from kusamushiri.settings import AccountSettings, AccountSettingsManager
from kusamushiri.target_read_probe import TargetReadRequest

APP_STYLE_SHEET = """
QWidget {
    font-family: "Noto Sans CJK JP", "Yu Gothic", sans-serif;
    font-size: 13px;
    font-weight: 400;
    color: #e3e9f3;
}
QMainWindow, QWidget#central { background: #11151c; }
QWidget#settingsRail, QWidget#workspace { background: #191f29; border-radius: 8px; }
QLabel { background: transparent; }
QLabel#appTitle { font-size: 22px; font-weight: 600; }
QLabel#subtitle, QLabel#statusLabel, QLabel#selectionCount { color: #a2afc2; }
QLabel#emptyTitle { font-size: 18px; color: #d2dbea; }
QLabel#emptyHint { color: #a2afc2; }
QGroupBox {
    font-size: 16px; font-weight: 600; border: none;
    border-top: 1px solid #303a49; margin-top: 18px; padding-top: 16px;
}
QGroupBox::title { subcontrol-origin: margin; left: 0px; padding-right: 10px; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTextEdit {
    background: #151b24; border: 1px solid #303a49;
    border-radius: 8px; padding: 5px 9px; selection-background-color: #455ba5;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QDateEdit:focus, QTextEdit:focus { border: 1px solid #8296ff; }
QComboBox QAbstractItemView {
    background: #191f29; color: #e3e9f3; selection-background-color: #455ba5;
    border: 1px solid #303a49; padding: 4px;
}
QWidget:disabled { color: #718096; }
QPushButton {
    min-height: 36px; padding: 0 12px; border-radius: 8px;
    border: 1px solid #8296ff; background: #8296ff; color: #11151c; font-weight: 600;
}
QPushButton:hover { background: #9cacff; border-color: #9cacff; }
QPushButton:pressed { background: #6b80e8; }
QPushButton:focus { border: 2px solid #d0d9ff; }
QPushButton#secondaryButton {
    background: #222b38; border: 1px solid #3b4759; color: #d1daea; font-weight: 400;
}
QPushButton#secondaryButton:hover { background: #303c50; }
QPushButton#dangerButton { background: #b85b70; border-color: #b85b70; color: #ffffff; }
QPushButton#dangerButton:hover { background: #ce6b80; }
QPushButton#quietDangerButton {
    background: transparent; border: 1px solid #6a3845; color: #eba3b2; font-weight: 400;
}
QPushButton#quietDangerButton:hover { background: #2e1d24; border-color: #b85b70; }
QPushButton#secondaryButton:focus, QPushButton#dangerButton:focus,
QPushButton#quietDangerButton:focus { border: 2px solid #d0d9ff; }
QPushButton:disabled, QPushButton#secondaryButton:disabled, QPushButton#dangerButton:disabled,
QPushButton#quietDangerButton:disabled {
    background: #242c39; border-color: #303a49; color: #718096;
}
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; }
QTableWidget {
    background: #151b24; alternate-background-color: #1a222e;
    border: 1px solid #303a49; border-radius: 8px;
    selection-background-color: #30436d; selection-color: #ffffff;
}
QHeaderView::section {
    background: #222b38; color: #bfcbdc; border: none;
    border-bottom: 1px solid #303a49; padding: 12px 8px; font-weight: 500;
}
QTableCornerButton::section { background: #222b38; border: none; }
QLabel#filterSummary { color: #a2afc2; padding: 4px 0; font-size: 12px; }
QProgressBar#progressBar {
    background: #151b24; border: 1px solid #303a49; border-radius: 5px;
    text-align: center; min-height: 18px; max-height: 18px;
}
QProgressBar#progressBar::chunk { background: #455ba5; border-radius: 4px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: #191f29; width: 8px; margin: 0; }
QScrollBar::handle:vertical { background: #435065; border-radius: 4px; min-height: 32px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QSplitter::handle { background: #303a49; height: 3px; }
"""


def remove_successful_rows(table: QTableWidget, results: list[PostActionResult]) -> None:
    succeeded = {
        (result.target.url, result.target.kind)
        for result in results
        if result.success
    }
    if not succeeded:
        return

    updates_enabled = table.updatesEnabled()
    table.setUpdatesEnabled(False)
    try:
        for row_index in range(table.rowCount() - 1, -1, -1):
            item = table.item(row_index, 0)
            if item is None:
                continue
            target = item.data(Qt.ItemDataRole.UserRole)
            if not isinstance(target, PostActionTarget):
                continue
            if (target.url, target.kind) in succeeded:
                table.removeRow(row_index)
    finally:
        table.setUpdatesEnabled(updates_enabled)


class XDeleterWindow(QMainWindow):
    start_browser_requested = Signal(str)  # account_name を渡す
    stop_browser_requested = Signal()
    check_login_requested = Signal()
    menu_diagnostic_requested = Signal(object)
    collect_requested = Signal(object)
    delete_requested = Signal(object)
    export_following_requested = Signal(object)
    collect_following_requested = Signal(str)
    unfollow_requested = Signal(object)
    fetch_last_posts_requested = Signal(object)
    # Emitted from the archive loader thread; Qt queues them onto the GUI thread.
    archive_progress = Signal(int, int)
    archive_loaded = Signal(object)  # ArchiveSelection
    archive_failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._pending_archive_request: CollectRequest | None = None
        self.archive_progress.connect(self._on_archive_progress)
        self.archive_loaded.connect(self._on_archive_loaded)
        self.archive_failed.connect(self._on_archive_failed)
        self._busy = False
        self._browser_running = False
        self._login_verified = False
        self._stop_pending = False
        self._rate_limit_message: str | None = None
        self._requested_action_count = 0
        self._requested_unfollow_count = 0
        self._requested_last_post_count = 0
        self.follow_dialog: FollowListDialog | None = None
        self._last_logged_in_username: str | None = None
        self._current_account: str | None = None
        self._last_collect_request: CollectRequest | None = None
        self._settings_manager = AccountSettingsManager()
        self._build_ui()
        self._setup_shortcuts()
        self._setup_auto_save_timer()
        self._restore_settings()
        self.setStyleSheet(APP_STYLE_SHEET)
        self.set_busy(False)
        self.update_status(tr("待機中..."))

    def _setup_shortcuts(self) -> None:
        self._shortcut_delete = QShortcut(QKeySequence("Ctrl+Return"), self)
        self._shortcut_delete.activated.connect(self._handle_delete)

        self._shortcut_refresh = QShortcut(QKeySequence("Ctrl+R"), self)
        self._shortcut_refresh.activated.connect(self._start_search)

        shortcut_help = QShortcut(QKeySequence("Ctrl+H"), self)
        shortcut_help.activated.connect(self._show_shortcut_help)

    def _setup_auto_save_timer(self) -> None:
        self._auto_save_timer = QTimer(self)
        self._auto_save_timer.timeout.connect(self._auto_save_settings)
        self.auto_save_interval_input.valueChanged.connect(self._update_auto_save_timer)
        self._update_auto_save_timer(self.auto_save_interval_input.value())

    def _update_auto_save_timer(self, interval_seconds: int) -> None:
        self._auto_save_timer.setInterval(interval_seconds * 1_000)
        self._auto_save_timer.start()

    def _auto_save_settings(self) -> None:
        self._save_settings()
        logger.debug("Settings saved automatically for account: %s", self._current_account)

    def _build_ui(self) -> None:
        self.setWindowTitle("Kusamushiri")
        self.resize(1440, 960)
        self.setMinimumSize(980, 640)

        central_widget = QWidget(self)
        central_widget.setObjectName("central")
        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(20, 20, 20, 20)
        root_layout.setSpacing(10)
        self.setCentralWidget(central_widget)

        title = QLabel("Kusamushiri")
        title.setObjectName("appTitle")
        heading = QHBoxLayout()
        heading.addWidget(title)
        subtitle = QLabel(tr("ポストを確認して、必要なものだけ整理。"))
        subtitle.setObjectName("subtitle")
        heading.addWidget(subtitle)
        heading.addStretch(1)
        self.load_recipe_button = QPushButton(tr("TOML設定を読み込む"))
        self.load_recipe_button.setObjectName("secondaryButton")
        self.load_recipe_button.setToolTip(tr("ブラウザと処理を停止してから、CLIのTOML設定を読み込みます。"))
        self.load_recipe_button.clicked.connect(self._handle_load_recipe)
        heading.addWidget(self.load_recipe_button)
        self.ops_settings_button = QPushButton(tr("運用設定"))
        self.ops_settings_button.setObjectName("secondaryButton")
        self.ops_settings_button.setToolTip(tr("待機・再試行、通信方式、診断、プロファイル管理などの低頻度の設定を開きます。"))
        self.ops_settings_button.clicked.connect(self._show_ops_dialog)
        heading.addWidget(self.ops_settings_button)
        root_layout.addLayout(heading)

        self.recipe_source_label = QLabel()
        self.recipe_source_label.setWordWrap(True)
        self.recipe_source_label.hide()
        root_layout.addWidget(self.recipe_source_label)

        body_layout = QHBoxLayout()
        body_layout.setSpacing(12)
        root_layout.addLayout(body_layout, 1)

        self.settings_scroll = QScrollArea()
        self.settings_scroll.setWidgetResizable(True)
        self.settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rail = QWidget()
        rail.setObjectName("settingsRail")
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(16, 12, 16, 12)
        rail_layout.setSpacing(12)
        rail_layout.addWidget(self._build_account_group())
        rail_layout.addWidget(self._build_filter_group())
        rail_layout.addWidget(self._build_details_group())
        self.details_summary_label = QLabel()
        self.details_summary_label.setObjectName("filterSummary")
        self.details_summary_label.setWordWrap(True)
        self.details_summary_label.hide()
        rail_layout.addWidget(self.details_summary_label)
        rail_layout.addStretch(1)
        self.settings_scroll.setWidget(rail)
        self.settings_scroll.setMinimumWidth(340)
        self.settings_scroll.setMaximumWidth(400)
        body_layout.addWidget(self.settings_scroll)

        workspace = QWidget()
        workspace.setObjectName("workspace")
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(16, 12, 16, 16)
        self.filter_summary = QLabel("")
        self.filter_summary.setObjectName("filterSummary")
        self.filter_summary.setWordWrap(True)
        self.filter_summary.hide()
        workspace_layout.addWidget(self.filter_summary)
        workspace_layout.addWidget(self._build_preview_group(), 1)
        workspace_layout.addWidget(self._build_log_group())
        body_layout.addWidget(workspace, 1)

        self._build_ops_dialog()
        root_layout.addWidget(self._build_progress_bar())

        footer_layout = QHBoxLayout()
        footer_layout.setSpacing(10)

        self.select_all_button = QPushButton(tr("すべて選択/解除"))
        self.select_all_button.setObjectName("secondaryButton")
        self.select_all_button.clicked.connect(self._handle_toggle_all)

        self.status_label = QLabel(tr("待機中..."))
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(0)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.help_button = QPushButton(tr("使い方"))
        self.help_button.setObjectName("secondaryButton")
        self.help_button.setToolTip(tr("使い方とショートカット (Ctrl+H)"))
        self.help_button.clicked.connect(self._show_shortcut_help)

        self.language_combo = QComboBox()
        self.language_combo.setToolTip(tr("言語 / Language"))
        for code, display_name in LANGUAGE_NAMES.items():
            self.language_combo.addItem(display_name, userData=code)
        self.language_combo.setCurrentIndex(self.language_combo.findData(get_language()))
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)

        self.stop_button = QPushButton(tr("ブラウザ停止 / 処理中止"))
        self.stop_button.setObjectName("secondaryButton")
        self.stop_button.clicked.connect(self._on_stop_browser_clicked)

        self.delete_button = QPushButton(tr("チェック項目を削除/解除"))
        self.delete_button.setObjectName("dangerButton")
        self.delete_button.clicked.connect(self._handle_delete)

        self.preview_toolbar.insertWidget(0, self.select_all_button)
        footer_layout.addWidget(self.status_label, 1)
        footer_layout.addWidget(self.language_combo)
        footer_layout.addWidget(self.help_button)
        footer_layout.addWidget(self.stop_button)
        footer_layout.addWidget(self.delete_button)
        root_layout.addLayout(footer_layout)
        self.archive_path_input.textChanged.connect(lambda: self.set_busy(self._busy))
        self.action_enabled_checkbox.toggled.connect(lambda: self.set_busy(self._busy))
        # The unchecked checkable group box disables its container while the
        # layout settles; re-enable so set_busy alone controls availability.
        self.details_container.setEnabled(True)
        self.table_manager = PostTableManager(
            table=self.table,
            select_all_button=self.select_all_button,
            on_status_update=self.update_status,
            on_busy=self.set_busy,
        )

    def _build_policy_group(self) -> QGroupBox:
        additional_policy = QGroupBox(tr("待機・通信方式"))
        policy_layout = QGridLayout(additional_policy)
        policy_layout.setVerticalSpacing(4)
        self.action_wait_limit_mode_combo = QComboBox()
        for value in ('per-wait', 'total'):
            self.action_wait_limit_mode_combo.addItem(value, userData=value)
        self.action_ancillary_rate_limit_mode_combo = QComboBox()
        for value in ('global', 'isolate-known'):
            self.action_ancillary_rate_limit_mode_combo.addItem(value, userData=value)
        self.action_traffic_policy_combo = QComboBox()
        for value in ('off', 'report', 'enforce'):
            self.action_traffic_policy_combo.addItem(value, userData=value)
        for combo in (self.action_traffic_policy_combo, self.action_ancillary_rate_limit_mode_combo):
            combo.setToolTip(tr("ブラウザ起動前に設定します。変更するにはブラウザを停止してください。"))
        self.action_interval_jitter_input = QDoubleSpinBox()
        self.action_interval_jitter_input.setRange(0.0, 86400.0)
        policy_layout.addWidget(QLabel(tr("待機上限の方式")), 0, 0)
        policy_layout.addWidget(self.action_wait_limit_mode_combo, 0, 1)
        policy_layout.addWidget(QLabel(tr("補助通信の制限方式")), 1, 0)
        policy_layout.addWidget(self.action_ancillary_rate_limit_mode_combo, 1, 1)
        policy_layout.addWidget(QLabel(tr("通信ポリシー")), 2, 0)
        policy_layout.addWidget(self.action_traffic_policy_combo, 2, 1)
        policy_layout.addWidget(QLabel(tr("ランダム追加待機（秒）")), 3, 0)
        policy_layout.addWidget(self.action_interval_jitter_input, 3, 1)
        return additional_policy

    def _build_ops_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("運用設定"))
        dialog.setModal(False)
        dialog.setMinimumWidth(580)
        layout = QVBoxLayout(dialog)
        layout.addWidget(self.retry_settings_widget)
        layout.addWidget(self._build_policy_group())
        profile_group = QGroupBox(tr("プロファイル管理"))
        profile_layout = QHBoxLayout(profile_group)
        profile_layout.addWidget(self.add_profile_button)
        profile_layout.addWidget(self.rename_profile_button)
        profile_layout.addWidget(self.delete_profile_button)
        layout.addWidget(profile_group)
        following = QGroupBox(tr("フォローの整理"))
        following_layout = QVBoxLayout(following)
        following_layout.addWidget(self.manage_following_button)
        following_layout.addWidget(self.export_following_button)
        layout.addWidget(following)
        advanced = QGroupBox(tr("診断・運用設定"))
        advanced_fields = QVBoxLayout(advanced)
        advanced_fields.addWidget(QLabel(tr("表示中の投稿URL")))
        advanced_fields.addWidget(self.target_read_url_input)
        advanced_fields.addWidget(self.menu_diagnostic_button)
        advanced_fields.addWidget(self.current_post_action_button)
        layout.addWidget(advanced)
        layout.addStretch(1)
        self.ops_dialog = dialog

    def _show_ops_dialog(self) -> None:
        self.ops_dialog.show()
        self.ops_dialog.raise_()
        self.ops_dialog.activateWindow()

    def _build_account_group(self) -> QGroupBox:
        group = QGroupBox(tr("アカウント"))
        layout = QGridLayout(group)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(4)

        self.account_combo = QComboBox()
        self.account_combo.setEditable(True)
        self.account_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.account_combo.activated.connect(self._on_account_index_activated)
        account_editor = self.account_combo.lineEdit()
        if account_editor is not None:
            account_editor.editingFinished.connect(self._commit_typed_account)

        self.add_profile_button = QPushButton(tr("プロファイル追加"))
        self.add_profile_button.setObjectName("secondaryButton")
        self.add_profile_button.setToolTip(tr("新しいログイン用プロファイルを作成して選択します。"))
        self.add_profile_button.clicked.connect(self._add_profile)

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("your_account")
        self.username_input.setToolTip(tr("整理するXアカウントのIDです。ログインしたアカウントと照合します。"))
        self.account_combo.setToolTip(tr("プロファイルは、この端末に保存するログイン状態と設定の入れ物です。"))

        self.mode_combo = QComboBox()
        self.mode_combo.addItem(tr("プロフィール走査"), userData="profile")
        self.mode_combo.addItem(tr("高度な検索"), userData="search")

        self.max_posts_input = QSpinBox()
        self.max_posts_input.setRange(1, 2_147_483_647)
        self.max_posts_input.setValue(50)

        self.auto_save_interval_input = QSpinBox()
        self.auto_save_interval_input.setRange(10, 3600)
        self.auto_save_interval_input.setValue(60)
        self.auto_save_interval_input.setToolTip(tr("設定を自動保存する間隔です。"))

        self.start_button = QPushButton(tr("ブラウザ起動＆ログイン"))
        self.start_button.clicked.connect(self._handle_start_browser)
        self.rename_profile_button = QPushButton(tr("名前変更"))
        self.rename_profile_button.clicked.connect(self._rename_profile)
        self.delete_profile_button = QPushButton(tr("プロファイル削除"))
        self.delete_profile_button.clicked.connect(self._delete_profile)
        self.login_account_label = QLabel(tr("ログイン未確認"))
        self.export_following_button = QPushButton(tr("フォローリストをエクスポート"))
        self.export_following_button.setObjectName("secondaryButton")
        self.export_following_button.setToolTip(
            tr("X アカウントIDのフォロー一覧を CSV（または JSON）で保存します。")
        )
        self.export_following_button.clicked.connect(self._handle_export_following)
        self.manage_following_button = QPushButton(tr("フォローを整理"))
        self.manage_following_button.setObjectName("secondaryButton")
        self.manage_following_button.setToolTip(
            tr("フォロー一覧を取得して確認し、選んだアカウントだけフォローを解除します。")
        )
        self.manage_following_button.clicked.connect(self._handle_manage_following)
        self.target_read_url_input = QLineEdit()
        self.target_read_url_input.setPlaceholderText("https://x.com/author/status/123")
        self.target_read_url_input.setToolTip(tr("元のブラウザタブで表示中の投稿URL。ページ移動や投稿の保存は行いません。"))
        self.menu_diagnostic_button = QPushButton(tr("メニューを診断（削除しません）"))
        self.menu_diagnostic_button.setObjectName("secondaryButton")
        self.menu_diagnostic_button.setToolTip(tr("開いたメニューはそのまま読みます。閉じていれば本人投稿の「…」だけを1回開きます。削除項目は押しません。"))
        self.menu_diagnostic_button.clicked.connect(self._handle_menu_diagnostic)
        self.current_post_action_button = QPushButton(tr("表示中のこの1投稿を削除…"))
        self.current_post_action_button.setObjectName("dangerButton")
        self.current_post_action_button.clicked.connect(self._handle_current_post_delete)

        for button in (self.add_profile_button, self.rename_profile_button):
            button.setObjectName("secondaryButton")
            button.setStyleSheet("font-size: 11px; padding: 0 5px;")
        # Deleting a login profile is irreversible; keep it visibly apart from add/rename.
        self.delete_profile_button.setStyleSheet("font-size: 11px; padding: 0 5px;")
        self.delete_profile_button.setObjectName("quietDangerButton")
        layout.addWidget(QLabel(tr("プロファイル選択")), 0, 0, 1, 2)
        layout.addWidget(self.account_combo, 1, 0, 1, 2)
        layout.addWidget(QLabel(tr("X アカウントID")), 3, 0, 1, 2)
        layout.addWidget(self.username_input, 4, 0, 1, 2)
        layout.addWidget(self.login_account_label, 9, 0, 1, 2)
        layout.addWidget(self.start_button, 10, 0, 1, 2)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 1)
        return group

    def _build_filter_group(self) -> QGroupBox:
        group = QGroupBox(tr("絞り込み"))
        layout = QGridLayout(group)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(4)

        self.media_filter_combo = QComboBox()
        self.media_filter_combo.addItem(tr("すべて"), userData="all")
        self.media_filter_combo.addItem(tr("画像・動画ありのみ"), userData="with_media")
        self.media_filter_combo.addItem(tr("画像・動画なしのみ"), userData="without_media")

        self.post_kind_combo = QComboBox()
        self.post_kind_combo.addItem(tr("通常ポストのみ"), userData="posts")
        self.post_kind_combo.addItem(tr("リポストのみ"), userData="reposts")
        self.post_kind_combo.addItem(tr("通常ポスト + リポスト"), userData="all")
        self.post_kind_combo.addItem(tr("いいねしたポスト（いいね取り消し）"), userData="likes")
        self.post_kind_combo.setItemData(
            self.post_kind_combo.findData("likes"),
            tr("プロフィールのいいね欄を走査し、チェックしたポストのいいねを取り消します。"),
            Qt.ItemDataRole.ToolTipRole,
        )
        self.post_kind_combo.currentIndexChanged.connect(self._update_mode_availability)

        self.since_date_checkbox = QCheckBox(tr("この日以降"))
        self.since_date_checkbox.toggled.connect(self._toggle_since_date)

        self.since_date_input = QDateEdit(QDate.currentDate())
        self.since_date_input.setCalendarPopup(True)
        self.since_date_input.setDisplayFormat("yyyy-MM-dd")
        self.since_date_input.setEnabled(False)
        self.since_date_input.setToolTip(tr("指定した日付を含む、それ以降のポストを対象にします。"))

        self.until_date_checkbox = QCheckBox(tr("この日以前"))
        self.until_date_checkbox.toggled.connect(self._toggle_until_date)

        self.until_date_input = QDateEdit(QDate.currentDate())
        self.until_date_input.setCalendarPopup(True)
        self.until_date_input.setDisplayFormat("yyyy-MM-dd")
        self.until_date_input.setEnabled(False)
        self.until_date_input.setToolTip(tr("指定した日付を含む、それ以前のポストを対象にします。"))

        self.older_than_checkbox = QCheckBox(tr("今から"))
        self.older_than_checkbox.setToolTip(
            tr("指定した日数より前のポストだけを対象にします。CLIの --older-than と同じ数え方で、ちょうど指定日数前の日は含みません。")
        )
        self.older_than_checkbox.toggled.connect(self._toggle_older_than)

        self.older_than_days_input = QSpinBox()
        self.older_than_days_input.setRange(0, 36500)
        self.older_than_days_input.setValue(30)
        self.older_than_days_input.setEnabled(False)

        self.collect_button = QPushButton(tr("ポストを収集＆プレビュー"))
        self.collect_button.clicked.connect(self._handle_collect)
        layout.addWidget(QLabel(tr("収集モード")), 0, 0, 1, 2)
        layout.addWidget(self.mode_combo, 1, 0, 1, 2)
        layout.addWidget(QLabel(tr("メディア条件")), 2, 0, 1, 2)
        layout.addWidget(self.media_filter_combo, 3, 0, 1, 2)
        layout.addWidget(QLabel(tr("対象種別")), 4, 0, 1, 2)
        layout.addWidget(self.post_kind_combo, 5, 0, 1, 2)
        layout.addWidget(self.since_date_checkbox, 6, 0)
        layout.addWidget(self.since_date_input, 6, 1)
        layout.addWidget(self.until_date_checkbox, 7, 0)
        layout.addWidget(self.until_date_input, 7, 1)
        # One row spanning both columns so the narrow rail never has to widen for it.
        self.older_than_days_input.setFixedWidth(84)
        relative_layout = QHBoxLayout()
        relative_layout.setSpacing(6)
        relative_layout.addWidget(self.older_than_checkbox)
        relative_layout.addWidget(self.older_than_days_input)
        relative_layout.addWidget(QLabel(tr("日より前のみ")))
        relative_layout.addStretch(1)
        layout.addLayout(relative_layout, 8, 0, 1, 2)
        layout.addWidget(QLabel(tr("取得上限件数")), 9, 0, 1, 2)
        layout.addWidget(self.max_posts_input, 10, 0, 1, 2)
        layout.addWidget(self.collect_button, 11, 0, 1, 2)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 1)
        return group

    def _build_details_group(self) -> QGroupBox:
        group = QGroupBox(tr("詳細条件"))
        group.setCheckable(True)
        group.setChecked(False)
        outer = QVBoxLayout(group)
        outer.setContentsMargins(0, 0, 0, 0)
        self.details_container = QWidget()
        layout = QGridLayout(self.details_container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(4)

        self.reply_only_checkbox = QCheckBox(tr("リプライのみ"))
        self.min_likes_input = QSpinBox()
        self.min_likes_input.setRange(0, 2_147_483_647)
        self.min_replies_input = QSpinBox()
        self.min_replies_input.setRange(0, 2_147_483_647)
        # The 10-digit range makes the default minimum width too wide for two side by side.
        for spin in (self.min_likes_input, self.min_replies_input):
            spin.setMinimumWidth(80)
            spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.include_keywords_input = QLineEdit()
        self.include_keywords_input.setPlaceholderText(tr("例: 懸賞, キャンペーン"))
        self.include_keywords_input.setToolTip(
            tr("いずれかのキーワードを本文に含むポストだけを対象にします。カンマ区切りで複数指定できます。")
        )
        self.exclude_keywords_input = QLineEdit()
        self.exclude_keywords_input.setPlaceholderText(tr("例: 固定, 大事"))
        self.exclude_keywords_input.setToolTip(
            tr("いずれかのキーワードを本文に含むポストを対象から外します。カンマ区切りで複数指定できます。")
        )
        self.archive_path_input = QLineEdit()
        self.archive_path_input.setPlaceholderText(tr("空欄ならXから収集"))
        self.output_dir_input = QLineEdit()
        self.output_dir_input.setPlaceholderText(tr("空欄ならホームフォルダ"))
        self.import_archive_button = QPushButton(tr("X のアーカイブから読み込み"))
        self.import_archive_button.setObjectName("secondaryButton")
        self.import_archive_button.setToolTip(
            tr("X の「データのアーカイブ」(zip) からポストを読み込み、上の条件で絞り込みます。検索で見つからない古いポストも対象にできます。")
        )
        self.import_archive_button.clicked.connect(self._handle_import_archive)
        self.archive_oldest_first_checkbox = QCheckBox(tr("アーカイブは古い順に読み込む"))
        self.archive_oldest_first_checkbox.setToolTip(
            tr("アーカイブから読み込むとき、最も古いポストから取得上限件数までを古い順に並べます。")
        )

        layout.addWidget(self.reply_only_checkbox, 0, 0, 1, 2)
        layout.addWidget(QLabel(tr("最低いいね数")), 1, 0)
        layout.addWidget(QLabel(tr("最低返信数")), 1, 1)
        layout.addWidget(self.min_likes_input, 2, 0)
        layout.addWidget(self.min_replies_input, 2, 1)
        layout.addWidget(QLabel(tr("含むキーワード")), 3, 0, 1, 2)
        layout.addWidget(self.include_keywords_input, 4, 0, 1, 2)
        layout.addWidget(QLabel(tr("除外キーワード")), 5, 0, 1, 2)
        layout.addWidget(self.exclude_keywords_input, 6, 0, 1, 2)
        layout.addWidget(QLabel(tr("アーカイブのパス")), 7, 0, 1, 2)
        layout.addWidget(self.archive_path_input, 8, 0, 1, 2)
        layout.addWidget(self.import_archive_button, 9, 0, 1, 2)
        layout.addWidget(self.archive_oldest_first_checkbox, 10, 0, 1, 2)
        layout.addWidget(QLabel(tr("一覧の保存先フォルダ")), 11, 0, 1, 2)
        layout.addWidget(self.output_dir_input, 12, 0, 1, 2)
        layout.addWidget(QLabel(tr("自動保存間隔(秒)")), 13, 0, 1, 2)

        layout.addWidget(self.auto_save_interval_input, 14, 0, 1, 2)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 1)
        self.details_container.hide()
        outer.addWidget(self.details_container)
        group.toggled.connect(self._toggle_details)
        for signal in (
            self.reply_only_checkbox.toggled,
            self.archive_oldest_first_checkbox.toggled,
        ):
            signal.connect(self._update_details_summary)
        self.min_likes_input.valueChanged.connect(self._update_details_summary)
        self.min_replies_input.valueChanged.connect(self._update_details_summary)
        self.include_keywords_input.textChanged.connect(self._update_details_summary)
        self.exclude_keywords_input.textChanged.connect(self._update_details_summary)
        self.archive_path_input.textChanged.connect(self._update_details_summary)
        return group

    def _toggle_details(self, checked: bool) -> None:
        self.details_container.setVisible(checked)
        # An unchecked checkable group box disables its children; keep them
        # enabled so set_busy stays the single source of truth for availability.
        self.details_container.setEnabled(True)

    def _update_details_summary(self) -> None:
        count = 0
        if self.reply_only_checkbox.isChecked():
            count += 1
        if self.min_likes_input.value() > 0:
            count += 1
        if self.min_replies_input.value() > 0:
            count += 1
        if self.include_keywords_input.text().strip():
            count += 1
        if self.exclude_keywords_input.text().strip():
            count += 1
        if self.archive_path_input.text().strip():
            count += 1
        if count:
            self.details_summary_label.setText(tr("詳細条件が {count} 件設定されています", count=count))
            self.details_summary_label.show()
        else:
            self.details_summary_label.hide()

    def _build_preview_group(self) -> QGroupBox:
        group = QGroupBox(tr("プレビューと削除/解除実行"))
        layout = QVBoxLayout(group)

        layout.setContentsMargins(0, 12, 0, 0)
        self.selection_count = QLabel(tr("全 0 件 / 処理対象 0 件"))
        self.selection_count.setObjectName("selectionCount")
        layout.addWidget(self.selection_count)
        self.retry_settings_widget = QGroupBox(tr("待機・再試行設定"))
        action_settings_layout = QVBoxLayout(self.retry_settings_widget)
        self.action_enabled_checkbox = QCheckBox(tr("削除/解除を有効にする"))
        self.action_enabled_checkbox.setChecked(True)
        action_options_layout = QHBoxLayout()
        action_options_layout.addWidget(self.action_enabled_checkbox)
        action_options_layout.addWidget(QLabel(tr("削除/解除間隔")))

        self.delete_interval_input = QDoubleSpinBox()
        self.delete_interval_input.setRange(0.0, 86400.0)
        self.delete_interval_input.setDecimals(1)
        self.delete_interval_input.setSingleStep(0.5)
        self.delete_interval_input.setValue(DEFAULT_ACTION_INTERVAL_SECONDS)
        self.delete_interval_input.setSuffix(tr(" 秒"))
        self.delete_interval_input.setToolTip(tr("各項目の削除/解除の間に待機する秒数です。0秒で項目間の待機なし。"))
        action_options_layout.addWidget(self.delete_interval_input)

        action_options_layout.addStretch(1)
        self.preview_toolbar = QHBoxLayout()
        layout.addLayout(self.preview_toolbar)
        layout.addLayout(action_options_layout)
        self.export_posts_button = QPushButton(tr("チェック項目を保存"))
        self.export_posts_button.setObjectName("secondaryButton")
        self.export_posts_button.setToolTip(tr("チェックした項目の本文や URL を CSV（または JSON）で保存します。削除前の控えに使えます。"))
        self.export_posts_button.clicked.connect(self._handle_export_posts)
        self.preview_toolbar.addStretch(1)
        self.preview_toolbar.addWidget(self.export_posts_button)
        retry_grid = QGridLayout()
        self.action_max_retries_input = QSpinBox()
        self.action_max_retries_input.setRange(0, 20)
        self.action_max_retries_input.setValue(3)
        retry_grid.addWidget(QLabel(tr("再試行上限")), 0, 0)
        retry_grid.addWidget(self.action_max_retries_input, 0, 1)
        self.action_retry_delay_seconds_input = QDoubleSpinBox()
        self.action_retry_delay_seconds_input.setRange(0.0, 86400.0)
        self.action_retry_delay_seconds_input.setToolTip(tr("ローカル再試行の初期待機。0秒で無効。サーバー指定がなければ再送せず停止します。"))
        self.action_retry_delay_seconds_input.setValue(60.0)
        retry_grid.addWidget(QLabel(tr("再試行の初期待機（秒）")), 1, 0)
        retry_grid.addWidget(self.action_retry_delay_seconds_input, 1, 1)
        self.action_retry_max_delay_seconds_input = QDoubleSpinBox()
        self.action_retry_max_delay_seconds_input.setRange(0.0, 86400.0)
        self.action_retry_max_delay_seconds_input.setToolTip(tr("ローカルのバックオフ・通信休止の上限。0秒でローカル分を無効。サーバー期限は短縮しません。"))
        self.action_retry_max_delay_seconds_input.setValue(900.0)
        retry_grid.addWidget(QLabel(tr("待機増加の上限（秒）")), 2, 0)
        retry_grid.addWidget(self.action_retry_max_delay_seconds_input, 2, 1)
        self.action_retry_max_wait_seconds_input = QDoubleSpinBox()
        self.action_retry_max_wait_seconds_input.setRange(0.0, 86400.0)
        self.action_retry_max_wait_seconds_input.setToolTip(tr("1回の必要待機の許容上限。0秒なら待機が必要な時点で期限を保持して停止します。"))
        self.action_retry_max_wait_seconds_input.setValue(1800.0)
        retry_grid.addWidget(QLabel(tr("1回の待機上限（秒）")), 3, 0)
        retry_grid.addWidget(self.action_retry_max_wait_seconds_input, 3, 1)
        self.action_batch_size_input = QSpinBox()
        self.action_batch_size_input.setRange(0, 10000)
        self.action_batch_size_input.setValue(RetryPolicy().batch_size)
        retry_grid.addWidget(QLabel(tr("定期休止の完了件数（0で無効）")), 4, 0)
        retry_grid.addWidget(self.action_batch_size_input, 4, 1)
        self.action_batch_pause_seconds_input = QDoubleSpinBox()
        self.action_batch_pause_seconds_input.setRange(0.0, 86400.0)
        self.action_batch_pause_seconds_input.setToolTip(tr("完了件数ごとの定期休止。0秒で無効です。"))
        self.action_batch_pause_seconds_input.setValue(RetryPolicy().batch_pause_seconds)
        retry_grid.addWidget(QLabel(tr("定期休止（秒）")), 5, 0)
        retry_grid.addWidget(self.action_batch_pause_seconds_input, 5, 1)
        self.action_max_cooldowns_input = QSpinBox()
        self.action_max_cooldowns_input.setRange(0, 20)
        self.action_max_cooldowns_input.setValue(RetryPolicy().max_cooldowns)
        retry_grid.addWidget(QLabel(tr("サーバー指定なしの休止回数")), 6, 0)
        retry_grid.addWidget(self.action_max_cooldowns_input, 6, 1)
        self.action_cooldown_delay_seconds_input = QDoubleSpinBox()
        self.action_cooldown_delay_seconds_input.setRange(0.0, 86400.0)
        self.action_cooldown_delay_seconds_input.setToolTip(tr("サーバー期限がないときの代替休止。0秒なら自動再送せず停止します。"))
        self.action_cooldown_delay_seconds_input.setValue(RetryPolicy().cooldown_delay_seconds)
        retry_grid.addWidget(QLabel(tr("通信休止の初期待機（秒）")), 7, 0)
        retry_grid.addWidget(self.action_cooldown_delay_seconds_input, 7, 1)
        self.action_rate_limit_interval_seconds_input = QDoubleSpinBox()
        self.action_rate_limit_interval_seconds_input.setRange(0.0, 86400.0)
        self.action_rate_limit_interval_seconds_input.setToolTip(tr("制限後の項目間隔の最低値。0秒でこの最低値を無効にします。"))
        self.action_rate_limit_interval_seconds_input.setValue(RetryPolicy().rate_limit_interval_seconds)
        retry_grid.addWidget(QLabel(tr("制限後の最低項目間隔（秒）")), 8, 0)
        retry_grid.addWidget(self.action_rate_limit_interval_seconds_input, 8, 1)
        for row in range(retry_grid.rowCount()):
            item = retry_grid.itemAtPosition(row, 0)
            label = item.widget() if item is not None else None
            if isinstance(label, QLabel):
                label.setWordWrap(True)
                label.setMinimumWidth(0)
        retry_grid.setColumnStretch(0, 1)
        action_settings_layout.addLayout(retry_grid)
        self.retry_settings_button = QPushButton(tr("待機・再試行設定"))
        self.retry_settings_button.clicked.connect(self._show_action_settings)
        self.retry_settings_button.setObjectName("secondaryButton")
        self.preview_toolbar.addWidget(self.retry_settings_button)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels([
            tr("対象"),
            tr("本文"),
            "URL",
            tr("日時"),
            tr("種別"),
            tr("いいね"),
            tr("返信"),
            tr("メディア"),
            tr("リプライ"),
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(False)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        # Text width is fitted by PostTableManager so it keeps a readable minimum.
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(2, URL_COLUMN_WIDTH)
        for column in range(3, 9):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)

        table_container = QWidget()
        table_stack = QStackedLayout(table_container)
        table_stack.setStackingMode(QStackedLayout.StackingMode.StackAll)
        table_stack.setContentsMargins(0, 0, 0, 0)
        table_stack.addWidget(self.table)
        self.empty_state = QWidget()
        self.empty_state.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.setContentsMargins(16, 56, 16, 16)
        empty_layout.addStretch()
        self.empty_title = QLabel(tr("まだポストがありません"))
        self.empty_title.setObjectName("emptyTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint = QLabel(tr("ログイン後、条件を指定してポストを収集してください。"))
        self.empty_hint.setObjectName("emptyHint")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_title)
        empty_layout.addWidget(self.empty_hint)
        empty_layout.addStretch()
        table_stack.addWidget(self.empty_state)
        table_stack.setCurrentWidget(self.empty_state)
        layout.addWidget(table_container, 1)
        # Coalesce model notifications while collecting hundreds of rows.
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.timeout.connect(self._update_selection_summary)
        self.table.itemChanged.connect(self._schedule_selection_summary)
        self.table.model().rowsInserted.connect(self._schedule_selection_summary)
        self.table.model().rowsRemoved.connect(self._schedule_selection_summary)
        self.table.model().modelReset.connect(self._schedule_selection_summary)

        self.preview_text = QTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setFixedHeight(100)
        self.preview_text.setPlaceholderText(tr("行を選ぶと本文を表示します。処理するのはチェックした項目です。"))
        layout.addWidget(self.preview_text)
        self.table.itemSelectionChanged.connect(self._on_post_selected)

        return group

    def _show_action_settings(self) -> None:
        self._show_ops_dialog()

    def _build_log_group(self) -> QGroupBox:
        group = QGroupBox(tr("ログ"))
        group.setCheckable(True)
        group.setChecked(False)
        layout = QVBoxLayout(group)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setFixedHeight(120)
        self.log_text.hide()
        self.log_text.setPlaceholderText(tr("ステータスメッセージがここに記録されます。"))
        layout.addWidget(self.log_text)
        group.toggled.connect(self._toggle_log_visibility)
        return group

    def _schedule_selection_summary(self, *_args: object) -> None:
        self._selection_timer.start(0)

    def _update_selection_summary(self) -> None:
        count = self.table.rowCount()
        selected = sum(
            1 for row in range(count)
            if (item := self.table.item(row, 0)) is not None
            and item.checkState() == Qt.CheckState.Checked
        )
        self.selection_count.setText(tr("全 {count} 件 / 処理対象 {selected} 件", count=count, selected=selected))
        self.empty_state.setVisible(count == 0)

    def _set_empty_copy(self, title: str, hint: str) -> None:
        self.empty_title.setText(title)
        self.empty_hint.setText(hint)

    def _toggle_log_visibility(self, checked: bool) -> None:
        self.log_text.setVisible(checked)

    def _build_progress_bar(self) -> QProgressBar:
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("progressBar")
        self.progress_bar.setVisible(False)
        self.progress_bar.setValue(0)
        return self.progress_bar

    def show_progress(self, current: int, total: int) -> None:
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(current)
        self.progress_bar.setVisible(True)

    def hide_progress(self) -> None:
        self.progress_bar.setVisible(False)
        self.progress_bar.setValue(0)

    def set_busy(self, busy: bool) -> None:
        # A cancelled job still reports completion before the stop is acknowledged;
        # keep controls locked until on_browser_stopped so nothing queues behind it.
        busy = busy or self._stop_pending
        self._busy = busy
        enabled = not busy
        self._shortcut_delete.setEnabled(enabled)
        self._shortcut_refresh.setEnabled(enabled)
        self.account_combo.setEnabled(enabled)
        self.add_profile_button.setEnabled(enabled)
        can_manage = enabled and not self._browser_running and self._current_account != DEFAULT_ACCOUNT_NAME
        self.rename_profile_button.setEnabled(can_manage)
        self.delete_profile_button.setEnabled(can_manage)
        self.login_account_label.setText(
            tr("ログイン中: @{username}", username=self._last_logged_in_username)
            if self._login_verified and self._last_logged_in_username else tr("ログイン未確認")
        )
        self.start_button.setEnabled(enabled)
        self.load_recipe_button.setEnabled(enabled and not self._browser_running)
        for widget in (self.action_wait_limit_mode_combo, self.action_ancillary_rate_limit_mode_combo,
                       self.action_traffic_policy_combo, self.action_interval_jitter_input,
                       self.action_enabled_checkbox, self.archive_path_input, self.output_dir_input):
            widget.setEnabled(enabled)
        self.target_read_url_input.setEnabled(enabled)
        self.menu_diagnostic_button.setEnabled(
            enabled and self._browser_running and self._login_verified and bool(self._last_logged_in_username)
        )
        self.current_post_action_button.setEnabled(
            enabled and self._browser_running and self._login_verified and bool(self._last_logged_in_username)
            and self.action_enabled_checkbox.isChecked()
        )
        self.action_traffic_policy_combo.setEnabled(enabled and not self._browser_running)
        self.action_ancillary_rate_limit_mode_combo.setEnabled(enabled and not self._browser_running)
        self.collect_button.setEnabled(enabled and (self._login_verified or bool(self.archive_path_input.text().strip())))
        self.import_archive_button.setEnabled(enabled)
        self.export_following_button.setEnabled(enabled and self._login_verified)
        self.manage_following_button.setEnabled(enabled and self._login_verified)
        if self.follow_dialog is not None:
            self.follow_dialog.set_busy(busy, can_run=self._login_verified)
        self.delete_button.setEnabled(enabled and self._login_verified and self.table.rowCount() > 0 and self.action_enabled_checkbox.isChecked())
        self.delete_interval_input.setEnabled(enabled)
        self.retry_settings_button.setEnabled(enabled)
        self.action_max_retries_input.setEnabled(enabled)
        self.action_retry_delay_seconds_input.setEnabled(enabled)
        self.action_retry_max_delay_seconds_input.setEnabled(enabled)
        self.action_retry_max_wait_seconds_input.setEnabled(enabled)
        self.action_batch_size_input.setEnabled(enabled)
        self.action_batch_pause_seconds_input.setEnabled(enabled)
        self.action_max_cooldowns_input.setEnabled(enabled)
        self.action_cooldown_delay_seconds_input.setEnabled(enabled)
        self.action_rate_limit_interval_seconds_input.setEnabled(enabled)
        self.table.setEnabled(enabled)
        self.select_all_button.setEnabled(enabled and self.table.rowCount() > 0)
        self.export_posts_button.setEnabled(enabled and self.table.rowCount() > 0)
        self.stop_button.setEnabled(self._browser_running or busy)
        if not busy:
            self.hide_progress()

    def update_status(self, text: str) -> None:
        logger.debug("Status update: %s", text)
        self.status_label.setText(text)
        self.log_text.append(f"[{datetime.now().strftime('%H:%M:%S')}] {text}")

    def _show_shortcut_help(self) -> None:
        QMessageBox.information(
            self,
            tr("使い方とショートカット"),
            tr(
                "プロファイルは端末内のログイン状態と設定、X アカウントIDは整理する対象です。\n\n"
                "1. ブラウザを起動してログインします。\n"
                "2. 条件を指定し、左側の条件欄の収集ボタンを押します。\n"
                "3. 行を選んで本文を確認し、チェックで処理対象を決めます。初期状態では全件が対象です。\n"
                "4. 必要ならチェック項目を保存し、削除/解除の確認へ進みます。\n\n"
                "停止後は成功・失敗・未処理の件数を確認してください。結果不明の操作は自動再試行しません。\n\n"
                "Ctrl+Enter : チェック項目を削除/解除\n"
                "Ctrl+R    : 検索/収集を実行\n"
                "Ctrl+H    : このヘルプを表示"
            ),
        )

    def _on_language_changed(self, _index: int) -> None:
        language = self.language_combo.currentData()
        if not isinstance(language, str):
            return
        self._settings_manager.save_language(language)
        # Widgets keep the current language until restart, so this notice uses the chosen one.
        QMessageBox.information(
            self,
            translate("言語を変更しました", language),
            translate("表示言語はアプリケーションの再起動後に切り替わります。", language),
        )

    def _on_post_selected(self) -> None:
        rows = self.table.selectedItems()
        if not rows:
            self.preview_text.clear()
            return
        selected_rows: set[int] = set()
        for item in rows:
            selected_rows.add(item.row())
        texts: list[str] = []
        for row in sorted(selected_rows):
            text_item = self.table.item(row, 1)
            url_item = self.table.item(row, 2)
            if text_item:
                texts.append(f"{text_item.text()}\n{url_item.text() if url_item else ''}")
        self.preview_text.setText("\n---\n".join(texts) if texts else "")

    def _update_filter_summary(self, request: CollectRequest | None = None) -> None:
        if request is None:
            self.filter_summary.setText("")
            self.filter_summary.hide()
            return
        parts: list[str] = []
        media_map = {"all": tr("すべて"), "with_media": tr("画像/動画あり"), "without_media": tr("画像/動画なし")}
        kind_map = {"posts": tr("ポストのみ"), "reposts": tr("リポストのみ"), "all": tr("すべて"), "likes": tr("いいね")}
        parts.append(tr("メディア: {value}", value=media_map.get(request.media_filter, request.media_filter)))
        parts.append(tr("種別: {value}", value=kind_map.get(request.post_kind_filter, request.post_kind_filter)))
        parts.append(tr("最大: {count}件", count=request.max_posts))
        if request.min_likes > 0:
            parts.append(tr("いいね≥{count}", count=request.min_likes))
        if request.min_replies > 0:
            parts.append(tr("返信≥{count}", count=request.min_replies))
        if request.since_date:
            parts.append(tr("{date}〜", date=request.since_date))
        if request.until_date:
            parts.append(tr("〜{date}", date=request.until_date))
        if request.include_keywords:
            parts.append(tr("含む: {keywords}", keywords=", ".join(request.include_keywords)))
        if request.exclude_keywords:
            parts.append(tr("除外: {keywords}", keywords=", ".join(request.exclude_keywords)))
        self.filter_summary.setText(" | ".join(parts))
        self.filter_summary.show()

    def show_login_wait_dialog(self) -> None:
        self._browser_running = True
        self.set_busy(False)
        QMessageBox.information(
            self,
            tr("ログイン待ち"),
            tr(
                "ブラウザが開きました。\n"
                "X に手動でログインし、ホーム画面が表示されたら OK を押してください。"
            ),
        )
        self.check_login_requested.emit()

    def on_rate_limited(self, message: str) -> None:
        # The job's result arrives next; it reports a stop and shows this instead of offering a retry.
        self._rate_limit_message = message

    def _job_stopped(self) -> bool:
        """Whether the finishing job was stopped by the user or by a rate limit."""
        return self._stop_pending or self._rate_limit_message is not None

    def _show_rate_limit(self, parent: QWidget | None = None) -> bool:
        message, self._rate_limit_message = self._rate_limit_message, None
        if message is None:
            return False
        QMessageBox.warning(parent or self, tr("X の利用制限"), message)
        return True

    def show_error(self, message: str) -> None:
        # A queued stop still owns the controls; on_browser_stopped releases them.
        self._rate_limit_message = None
        self.set_busy(False)
        QMessageBox.critical(self, tr("エラー"), message)

    def _handle_start_browser(self) -> None:
        if self._busy:
            return
        try:
            self._action_retry_policy().validate()
        except ValueError as error:
            QMessageBox.warning(self, tr("入力エラー"), str(error))
            return
        logger.info("GUI: Start Browser button clicked.")
        account_name = self._commit_typed_account(load_settings=False)
        if self._busy:  # Account switching first needs an acknowledged browser stop.
            return
        self._browser_running = True  # Keep profile management locked even if startup partially fails.
        self._login_verified = False
        self.set_busy(True)
        self.update_status(tr("ブラウザを起動しています..."))
        self.start_browser_requested.emit(account_name)

    def _stop_browser(self) -> None:
        self._stop_pending = True
        self.set_busy(True)
        self.update_status(tr("処理を中断してブラウザを停止しています..."))
        self.stop_browser_requested.emit()

    def on_browser_stopped(self) -> None:
        self._stop_pending = False
        self._browser_running = False
        self._login_verified = False
        self._last_logged_in_username = None
        self.set_busy(False)

    def _on_stop_browser_clicked(self) -> None:
        reply = QMessageBox.question(
            self,
            tr("ブラウザを停止"),
            tr("ブラウザを停止しますか？\n進行中の操作は安全な区切りで中断されます。"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._stop_browser()

    def _ensure_account_option(self, account_name: str) -> None:
        if self.account_combo.findText(account_name) < 0:
            self.account_combo.addItem(account_name)

        index = self.account_combo.findText(account_name)
        if index >= 0 and self.account_combo.currentIndex() != index:
            self.account_combo.setCurrentIndex(index)
        elif self.account_combo.currentText() != account_name:
            self.account_combo.setCurrentText(account_name)

    def _change_current_account(self, account_name: str, *, load_settings: bool) -> str:
        """アカウント選択が変更された時の処理"""
        normalized_account_name = self._settings_manager.resolve_account_name(account_name)
        if self._busy:
            return self._current_account or normalized_account_name
        self._ensure_account_option(normalized_account_name)
        if normalized_account_name == self._current_account:
            return normalized_account_name

        # 前のアカウント設定を保存
        if self._current_account:
            self._save_settings()

        # 新しいアカウント設定を読み込み
        self._current_account = normalized_account_name
        if load_settings:
            self._load_account_settings(normalized_account_name)
        self._login_verified = False
        self._last_logged_in_username = None
        self._last_collect_request = None
        if self.follow_dialog is not None:
            # The follow list belongs to the previous account's session.
            self.follow_dialog.close()
            self.follow_dialog.set_records("", [], False)
        self._clear_posts()
        self.preview_text.clear()
        self._update_filter_summary()
        if self._browser_running:
            self._stop_browser()
        else:
            self.set_busy(False)
        self.update_status(tr("アカウント '{name}' を選択しました。", name=normalized_account_name))
        logger.info("Switched to account: %s", normalized_account_name)
        return normalized_account_name

    def _rename_profile(self) -> None:
        if self._busy or self._browser_running or self._current_account in (None, DEFAULT_ACCOUNT_NAME):
            return
        name, accepted = QInputDialog.getText(self, tr("名前変更"), tr("新しいプロファイル名:"))
        if not accepted or not name.strip().removeprefix("@").strip():
            return
        new_name = normalize_account_name(name)
        if self.account_combo.findText(new_name) >= 0:
            QMessageBox.warning(self, tr("名前変更"), tr("同じ名前のプロファイルが既にあります。"))
            return
        try:
            self._save_settings()
            self._settings_manager.rename_account(self._current_account, new_name)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("名前変更"), str(error))
            return
        index = self.account_combo.findText(self._current_account)
        self.account_combo.setItemText(index, new_name)
        self._current_account = new_name
        self.update_status(tr("プロファイル名を '{name}' に変更しました。", name=new_name))

    def _delete_profile(self) -> None:
        if self._busy or self._browser_running or self._current_account in (None, DEFAULT_ACCOUNT_NAME):
            return
        name = self._current_account
        reply = QMessageBox.question(
            self, tr("プロファイル削除"), tr("'{name}' のログイン情報と設定を完全に削除しますか？\nXのアカウントやポストは削除されません。", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            self._settings_manager.delete_account(name)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("プロファイル削除"), str(error))
            return
        self.account_combo.removeItem(self.account_combo.findText(name))
        self._current_account = None  # Do not save the deleted account during switching.
        self._change_current_account(DEFAULT_ACCOUNT_NAME, load_settings=True)
        self._save_settings()
        self.update_status(tr("プロファイル '{name}' を削除しました。", name=name))

    def _add_profile(self) -> None:
        if self._busy:
            return
        name, accepted = QInputDialog.getText(self, tr("プロファイル追加"), tr("新しいプロファイル名:"))
        if not accepted or self._busy:
            return
        if not name.strip().removeprefix("@").strip():
            QMessageBox.warning(self, tr("プロファイル追加"), tr("プロファイル名を入力してください。"))
            return
        account_name = normalize_account_name(name)
        taken = (DEFAULT_ACCOUNT_NAME, *self._settings_manager.list_accounts(),
                 *(self.account_combo.itemText(index) for index in range(self.account_combo.count())))
        # Profile folders alias by case on Windows/macOS, so "Alice" and "alice" are the same profile.
        if account_name.casefold() in {taken_name.casefold() for taken_name in taken}:
            QMessageBox.warning(self, tr("プロファイル追加"), tr("同じ名前のプロファイルが既にあります。"))
            return

        try:
            get_account_profile_dir(account_name)
        except OSError as error:
            logger.exception("Failed to create profile for %s", account_name)
            QMessageBox.warning(self, tr("プロファイル追加"), tr("プロファイルを作成できませんでした: {error}", error=error))
            return

        # Initialize every setting so legacy unprefixed settings cannot leak into a new profile.
        self._settings_manager.save_account_settings(
            account_name, AccountSettings(since_date="", until_date="")
        )
        self._change_current_account(account_name, load_settings=True)
        self._save_settings()
        self.update_status(tr("プロファイル '{name}' を追加しました。ブラウザを起動してログインしてください。", name=account_name))

    def _on_account_index_activated(self, index: int) -> None:
        self._change_current_account(self.account_combo.itemText(index), load_settings=True)

    def _commit_typed_account(self, load_settings: bool = False) -> str:
        return self._change_current_account(self.account_combo.currentText(), load_settings=load_settings)

    def _set_combo_current_data(self, combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _handle_load_recipe(self) -> None:
        if self._busy or self._browser_running:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("TOML設定を読み込む"), str(Path.cwd()), "TOML (*.toml)",
        )
        if not path:
            return
        try:
            self._apply_recipe(load_recipe(Path(path)))
        except (RecipeError, ValueError, OverflowError, OSError) as error:
            QMessageBox.warning(self, tr("設定を読み込めません"), str(error))

    def _apply_recipe(self, recipe: Recipe) -> None:
        if self._busy or self._browser_running:
            raise RecipeError(tr("設定を読み込む前にブラウザと処理を停止してください。"))
        account = self._settings_manager.resolve_account_name(recipe.profile or self._current_account)
        base = self._settings_manager.load_account_settings(account)
        options = recipe.collect
        request = options.to_request(options.user or "recipe_validation")
        request.validate()
        policy = recipe.delete.retry_policy if recipe.delete is not None else RetryPolicy()
        settings = replace(
            base,
            username=options.user or "",
            search_mode=request.search_mode,
            max_posts=options.max_posts,
            media_filter=options.media,
            post_kind_filter=options.kind,
            reply_only=options.replies_only,
            min_likes=options.min_likes,
            min_replies=options.min_replies,
            since_date=request.since_date.isoformat() if request.since_date else "",
            until_date=(options.until.isoformat() if options.until else "") if options.older_than_days is not None else (request.until_date.isoformat() if request.until_date else ""),
            since_date_enabled=request.since_date is not None,
            until_date_enabled=(options.until is not None) if options.older_than_days is not None else (request.until_date is not None),
            older_than_enabled=options.older_than_days is not None,
            older_than_days=options.older_than_days or 0,
            include_keywords=", ".join(options.include),
            exclude_keywords=", ".join(options.exclude),
            archive_oldest_first=options.oldest_first,
            archive_path=str(recipe.archive_path) if recipe.archive_path is not None else "",
            output_dir=str(recipe.output_path),
            action_enabled=recipe.delete is not None,
            action_interval_seconds=recipe.delete.interval if recipe.delete is not None else DEFAULT_ACTION_INTERVAL_SECONDS,
            action_max_retries=policy.max_retries,
            action_retry_delay_seconds=policy.initial_delay_seconds,
            action_retry_max_delay_seconds=policy.max_delay_seconds,
            action_retry_max_wait_seconds=policy.max_wait_seconds,
            action_batch_size=policy.batch_size,
            action_batch_pause_seconds=policy.batch_pause_seconds,
            action_max_cooldowns=policy.max_cooldowns,
            action_cooldown_delay_seconds=policy.cooldown_delay_seconds,
            action_rate_limit_interval_seconds=policy.rate_limit_interval_seconds,
            action_wait_limit_mode=policy.wait_limit_mode,
            action_ancillary_rate_limit_mode=policy.ancillary_rate_limit_mode,
            action_traffic_policy=policy.traffic_policy,
            action_interval_jitter_seconds=policy.interval_jitter_seconds,
        )
        # Validate representability before changing either the active profile or its controls.
        for text, keywords in ((settings.include_keywords, options.include), (settings.exclude_keywords, options.exclude)):
            if parse_keywords(text) != keywords:
                raise RecipeError(tr("区切り文字を含むキーワードはGUIで読み込めません。TOMLを確認してください。"))
        for value, field in ((request.since_date, self.since_date_input), (request.until_date, self.until_date_input)):
            if value is not None and not field.minimumDate() <= QDate(value.year, value.month, value.day) <= field.maximumDate():
                raise RecipeError(tr("日付がGUIの入力範囲外です。TOMLを確認してください。"))
        numeric_fields = (
            ("max_posts", self.max_posts_input), ("min_likes", self.min_likes_input),
            ("min_replies", self.min_replies_input), ("action_interval_seconds", self.delete_interval_input),
            ("action_max_retries", self.action_max_retries_input),
            ("action_retry_delay_seconds", self.action_retry_delay_seconds_input),
            ("action_retry_max_delay_seconds", self.action_retry_max_delay_seconds_input),
            ("action_retry_max_wait_seconds", self.action_retry_max_wait_seconds_input),
            ("action_batch_size", self.action_batch_size_input),
            ("action_batch_pause_seconds", self.action_batch_pause_seconds_input),
            ("action_max_cooldowns", self.action_max_cooldowns_input),
            ("action_cooldown_delay_seconds", self.action_cooldown_delay_seconds_input),
            ("action_rate_limit_interval_seconds", self.action_rate_limit_interval_seconds_input),
            ("action_interval_jitter_seconds", self.action_interval_jitter_input),
        )
        for key, control in numeric_fields:
            value = getattr(settings, key)
            digits = 12 if isinstance(control, QDoubleSpinBox) else 0
            if not control.minimum() <= value <= control.maximum() or round(value, digits) != value:
                raise RecipeError(tr(
                    "{key}={value} はGUIで正確に扱えません（{minimum}〜{maximum}、小数{digits}桁）。",
                    key=key, value=value, minimum=control.minimum(), maximum=control.maximum(), digits=digits,
                ))
        self._change_current_account(account, load_settings=False)
        self._apply_account_settings(settings)
        self._last_collect_request = None
        self._clear_posts()
        self.preview_text.clear()
        self._update_filter_summary()
        self._save_settings()
        self.set_busy(False)
        self.recipe_source_label.setText(tr(
            "読み込み元: {name}。GUIではブラウザを表示し、削除前に必ず確認します。一覧の保存は手動です。相対日付は収集日で確定します。",
            name=recipe.path.name,
        ))
        self.recipe_source_label.setToolTip(str(recipe.path))
        self.recipe_source_label.show()
        self.update_status(tr("設定を読み込みました。内容を確認してから収集してください。"))

    def _restore_settings(self) -> None:
        # アカウント一覧の復元
        accounts = self._settings_manager.list_accounts()
        self.account_combo.clear()
        self.account_combo.addItem(DEFAULT_ACCOUNT_NAME)
        self.account_combo.addItems([account for account in accounts if account != DEFAULT_ACCOUNT_NAME])

        # 前回のアカウントを復元
        last_account = self._settings_manager.get_last_account()
        index = self.account_combo.findText(last_account)
        if index >= 0:
            self.account_combo.setCurrentIndex(index)
        else:
            self.account_combo.addItem(last_account)
            self.account_combo.setCurrentIndex(self.account_combo.findText(last_account))

        self._current_account = self.account_combo.currentText()
        self._load_account_settings(self._current_account)

    def _load_account_settings(self, account_name: str) -> None:
        """指定アカウントの設定を復元"""
        settings = self._settings_manager.load_account_settings(account_name)
        self.recipe_source_label.hide()
        self._apply_account_settings(settings)

    def _apply_account_settings(self, settings: AccountSettings) -> None:
        # Keep imported precision when profiles are saved and reloaded, without padding every value.
        for value, control in (
            (settings.action_interval_seconds, self.delete_interval_input),
            (settings.action_retry_delay_seconds, self.action_retry_delay_seconds_input),
            (settings.action_retry_max_delay_seconds, self.action_retry_max_delay_seconds_input),
            (settings.action_retry_max_wait_seconds, self.action_retry_max_wait_seconds_input),
            (settings.action_batch_pause_seconds, self.action_batch_pause_seconds_input),
            (settings.action_cooldown_delay_seconds, self.action_cooldown_delay_seconds_input),
            (settings.action_rate_limit_interval_seconds, self.action_rate_limit_interval_seconds_input),
            (settings.action_interval_jitter_seconds, self.action_interval_jitter_input),
        ):
            digits = len(f"{value:.12f}".rstrip("0").split(".")[1])
            control.setDecimals(max(1 if control is self.delete_interval_input else 2, digits))
            control.setValue(value)
        self.action_wait_limit_mode_combo.setCurrentText(settings.action_wait_limit_mode)
        self.action_ancillary_rate_limit_mode_combo.setCurrentText(settings.action_ancillary_rate_limit_mode)
        self.action_traffic_policy_combo.setCurrentText(settings.action_traffic_policy)
        self.action_enabled_checkbox.setChecked(settings.action_enabled)
        self.archive_path_input.setText(settings.archive_path)
        self.output_dir_input.setText(settings.output_dir)
        self.username_input.setText(settings.username)
        self._set_combo_current_data(self.mode_combo, settings.search_mode)
        self.max_posts_input.setValue(settings.max_posts)
        self._set_combo_current_data(self.media_filter_combo, settings.media_filter)
        self._set_combo_current_data(self.post_kind_combo, settings.post_kind_filter)
        self.reply_only_checkbox.setChecked(settings.reply_only)
        self.min_likes_input.setValue(settings.min_likes)
        self.min_replies_input.setValue(settings.min_replies)
        self.action_max_retries_input.setValue(settings.action_max_retries)
        self.action_batch_size_input.setValue(settings.action_batch_size)
        self.action_max_cooldowns_input.setValue(settings.action_max_cooldowns)
        self.auto_save_interval_input.setValue(settings.auto_save_interval_seconds)
        self.include_keywords_input.setText(settings.include_keywords)
        self.exclude_keywords_input.setText(settings.exclude_keywords)
        self.archive_oldest_first_checkbox.setChecked(settings.archive_oldest_first)

        today = QDate.currentDate().toString(Qt.DateFormat.ISODate)
        since_date = QDate.fromString(
            settings.since_date or today,
            Qt.DateFormat.ISODate,
        )
        until_date = QDate.fromString(
            settings.until_date or today,
            Qt.DateFormat.ISODate,
        )
        if since_date.isValid():
            self.since_date_input.setDate(since_date)
        if until_date.isValid():
            self.until_date_input.setDate(until_date)

        self.since_date_checkbox.setChecked(settings.since_date_enabled)
        self.until_date_checkbox.setChecked(settings.until_date_enabled)
        self.older_than_days_input.setValue(settings.older_than_days)
        self.older_than_checkbox.setChecked(settings.older_than_enabled)
        self._toggle_older_than(self.older_than_checkbox.isChecked())
        self._toggle_since_date(self.since_date_checkbox.isChecked())
        self._toggle_until_date(self.until_date_checkbox.isChecked())
        self._update_details_summary()

    def _save_settings(self) -> None:
        """現在のアカウント設定を保存"""
        if not self._current_account:
            self._current_account = normalize_account_name(self.account_combo.currentText())

        self._settings_manager.save_account_settings(
            self._current_account,
            AccountSettings(
                username=self.username_input.text().strip(),
                search_mode=self.mode_combo.currentData(),
                max_posts=self.max_posts_input.value(),
                media_filter=self.media_filter_combo.currentData(),
                post_kind_filter=self.post_kind_combo.currentData(),
                reply_only=self.reply_only_checkbox.isChecked(),
                min_likes=self.min_likes_input.value(),
                min_replies=self.min_replies_input.value(),
                action_wait_limit_mode=self.action_wait_limit_mode_combo.currentData(),
                action_ancillary_rate_limit_mode=self.action_ancillary_rate_limit_mode_combo.currentData(),
                action_traffic_policy=self.action_traffic_policy_combo.currentData(),
                action_interval_jitter_seconds=self.action_interval_jitter_input.value(),
                action_enabled=self.action_enabled_checkbox.isChecked(),
                archive_path=self.archive_path_input.text().strip(),
                output_dir=self.output_dir_input.text().strip(),
                action_interval_seconds=self.delete_interval_input.value(),
                action_max_retries=self.action_max_retries_input.value(),
                action_retry_delay_seconds=self.action_retry_delay_seconds_input.value(),
                action_retry_max_delay_seconds=self.action_retry_max_delay_seconds_input.value(),
                action_retry_max_wait_seconds=self.action_retry_max_wait_seconds_input.value(),
                action_batch_size=self.action_batch_size_input.value(),
                action_batch_pause_seconds=self.action_batch_pause_seconds_input.value(),
                action_max_cooldowns=self.action_max_cooldowns_input.value(),
                action_cooldown_delay_seconds=self.action_cooldown_delay_seconds_input.value(),
                action_rate_limit_interval_seconds=self.action_rate_limit_interval_seconds_input.value(),
                auto_save_interval_seconds=self.auto_save_interval_input.value(),
                since_date=self.since_date_input.date().toString(Qt.DateFormat.ISODate),
                until_date=self.until_date_input.date().toString(Qt.DateFormat.ISODate),
                since_date_enabled=self.since_date_checkbox.isChecked(),
                until_date_enabled=self.until_date_checkbox.isChecked(),
                older_than_days=self.older_than_days_input.value(),
                older_than_enabled=self.older_than_checkbox.isChecked(),
                include_keywords=self.include_keywords_input.text().strip(),
                exclude_keywords=self.exclude_keywords_input.text().strip(),
                archive_oldest_first=self.archive_oldest_first_checkbox.isChecked(),
            ),
        )

    def _normalized_username_input(self) -> str:
        return self.username_input.text().strip().removeprefix("@")

    def _confirm_account_match(self, target_username: str | None = None) -> bool:
        if not self._last_logged_in_username:
            return True

        input_username = self._normalized_username_input() if target_username is None else target_username
        if not input_username:
            return True
        if input_username.casefold() == self._last_logged_in_username.casefold():
            return True

        result = QMessageBox.question(
            self,
            tr("アカウント不一致"),
            tr(
                "現在ログイン中のアカウントと入力された対象アカウントが一致していません。\n"
                "ログイン中: @{logged_in}\n"
                "入力値: @{entered}\n\n"
                "フォロー・いいね・リポストの解除は、ログイン中のアカウントに対して実行されます。\n"
                "対象アカウントを確認してください。続行しますか？",
                logged_in=self._last_logged_in_username,
                entered=input_username,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return result == QMessageBox.StandardButton.Yes

    def _handle_menu_diagnostic(self) -> None:
        if self._busy or not self._browser_running or not self._login_verified or not self._last_logged_in_username:
            return
        request = TargetReadRequest(self.target_read_url_input.text().strip(), self._last_logged_in_username)
        try:
            request.validate()
        except ValueError:
            QMessageBox.warning(self, tr("メニュー診断"), tr("https://x.com/author/status/123 形式の投稿URLを入力してください。"))
            return
        self.set_busy(True)
        self.update_status(tr("メニュー候補を診断しています..."))
        self.menu_diagnostic_requested.emit(request)

    def on_menu_diagnosed(self, result: object) -> None:
        try:
            if type(result) is not MenuDiagnosticResult:
                raise ValueError("invalid_menu_diagnostic")
            fields = result.safe_fields()
        except Exception:
            fields = MenuDiagnosticResult("read_failed").safe_fields()
        if self._stop_pending:
            fields = MenuDiagnosticResult("cancelled_or_stale", fields["stage"], fields["caret_click_attempted"],
                                          inspection_mode=fields["inspection_mode"]).safe_fields()
        self.set_busy(False)
        self.update_status(tr("メニュー診断結果: {reason}", reason=fields["reason"]))
        dialog = QMessageBox(self)
        dialog.setWindowTitle(tr("メニュー診断（削除しません）"))
        dialog.setText(tr("開いたメニューはクリックせずに読みます。閉じていた場合も「…」だけの診断です。削除項目・確認ボタンは押していません。結果の詳細をコピーして共有できます。"))
        dialog.setDetailedText(json.dumps(fields, ensure_ascii=True, indent=2))
        dialog.setStandardButtons(QMessageBox.StandardButton.Ok)
        dialog.exec()

    def on_login_checked(self, is_logged_in: bool, current_username: str) -> None:
        if not is_logged_in:
            self._login_verified = False
            self._last_logged_in_username = None
            self.set_busy(False)
            return

        self._login_verified = True
        self._last_logged_in_username = current_username or None
        self.set_busy(False)
        if not current_username:
            return

        input_username = self._normalized_username_input()
        if not input_username:
            self.username_input.setText(current_username)
            self.update_status(tr("ログイン確認済み: @{username}", username=current_username))
            return

        if input_username.casefold() != current_username.casefold():
            logger.warning(
                "Logged-in username mismatch detected: logged_in=%s input=%s",
                current_username,
                input_username,
            )
            QMessageBox.warning(
                self,
                tr("アカウント不一致"),
                tr(
                    "現在ログイン中のアカウントと入力された対象アカウントが一致していません。\n"
                    "ログイン中: @{logged_in}\n"
                    "入力値: @{entered}\n\n"
                    "必要に応じて対象アカウントを修正してください。",
                    logged_in=current_username,
                    entered=input_username,
                ),
            )

    def _update_mode_availability(self) -> None:
        likes_selected = self.post_kind_combo.currentData() == "likes"
        self.mode_combo.setEnabled(not likes_selected)
        self.mode_combo.setToolTip(
            tr("いいねはプロフィールのいいね欄から収集するため、収集モードは使いません。") if likes_selected else ""
        )

    def _toggle_older_than(self, checked: bool) -> None:
        self.older_than_days_input.setEnabled(checked)

    def _toggle_since_date(self, checked: bool) -> None:
        self.since_date_input.setEnabled(checked)

    def _toggle_until_date(self, checked: bool) -> None:
        self.until_date_input.setEnabled(checked)

    def _handle_collect(self) -> None:
        if self._busy:
            return
        if self.archive_path_input.text().strip():
            self._handle_import_archive(use_saved_path=True)
            return
        logger.info("GUI: Collect Posts button clicked.")
        self._commit_typed_account(load_settings=False)

        if not self._login_verified:
            QMessageBox.information(self, tr("ログイン確認が必要"), tr("先にブラウザを起動してログインを確認してください。"))
            return

        request = self._build_collect_request()
        if request is None:
            return

        self._clear_posts()
        self.set_busy(True)
        self.show_progress(0, 0)
        self.update_status(tr("対象を収集しています..."))
        self._last_collect_request = request
        self._update_filter_summary(request)
        self._save_settings()
        self.collect_requested.emit(request)

    def _build_collect_request(self) -> CollectRequest | None:
        """Read the filter inputs; show a warning and return None when they are invalid."""
        since_date: date | None = None
        if self.since_date_checkbox.isChecked():
            selected_date = self.since_date_input.date()
            since_date = date(selected_date.year(), selected_date.month(), selected_date.day())

        until_date: date | None = None
        if self.until_date_checkbox.isChecked():
            selected_date = self.until_date_input.date()
            until_date = date(selected_date.year(), selected_date.month(), selected_date.day())

        if self.older_than_checkbox.isChecked():
            # Same counting as the CLI --older-than and recipe older_than_days:
            # the day exactly N days ago is excluded, so the inclusive until
            # bound is today - (N + 1); an explicit until wins when earlier.
            cutoff = date.today() - timedelta(days=self.older_than_days_input.value() + 1)
            until_date = cutoff if until_date is None else min(until_date, cutoff)

        if since_date is not None and until_date is not None and since_date > until_date:
            QMessageBox.warning(
                self,
                tr("日付範囲エラー"),
                tr("開始日が終了日より後の日付になっています。\n正しい範囲を指定してください。"),
            )
            return None

        request = CollectRequest(
            username=self.username_input.text().strip(),
            max_posts=self.max_posts_input.value(),
            media_filter=self.media_filter_combo.currentData(),
            is_reply=self.reply_only_checkbox.isChecked(),
            min_likes=self.min_likes_input.value(),
            min_replies=self.min_replies_input.value(),
            # Likes are listed only on the profile's likes timeline, never via search.
            search_mode="profile" if self.post_kind_combo.currentData() == "likes" else self.mode_combo.currentData(),
            post_kind_filter=self.post_kind_combo.currentData(),
            since_date=since_date,
            until_date=until_date,
            include_keywords=parse_keywords(self.include_keywords_input.text()),
            exclude_keywords=parse_keywords(self.exclude_keywords_input.text()),
        )

        try:
            request.validate()
        except ValueError as error:
            logger.warning("Collect request validation failed: %s", error)
            QMessageBox.warning(self, tr("入力エラー"), str(error))
            return None
        return request

    def _handle_import_archive(self, *, use_saved_path: bool = False) -> None:
        if self._busy:
            return
        logger.info("GUI: Import archive button clicked.")
        self._commit_typed_account(load_settings=False)
        request = self._build_collect_request()
        if request is None:
            return
        path_text = self.archive_path_input.text().strip()
        if not use_saved_path:
            path_text, _selected_filter = QFileDialog.getOpenFileName(
                self, tr("X のアーカイブを選択"), path_text or str(Path.home()),
                tr("X のアーカイブ (*.zip tweets.js tweets-part*.js tweet.js)"),
            )
        if not path_text:
            return
        self._pending_archive_request = request
        self._save_settings()
        self.set_busy(True)
        self.update_status(tr("アーカイブを読み込み中…"))
        self.show_progress(0, 0)
        # Parsing a large archive takes seconds; keep the window responsive meanwhile.
        threading.Thread(
            target=self._load_archive,
            args=(
                path_text,
                request,
                self._deleted_post_store().load(),
                self.archive_oldest_first_checkbox.isChecked(),
            ),
            name="archive-loader",
            daemon=True,
        ).start()

    def _load_archive(
        self, path_text: str, request: CollectRequest, deleted_ids: set[str], oldest_first: bool
    ) -> None:
        try:
            posts = load_archive_posts(
                path_text, fallback_username=request.username, on_progress=self.archive_progress.emit
            )
            selection = select_archive_posts(posts, request, deleted_ids, oldest_first=oldest_first)
        except ArchiveError as error:
            logger.warning("Archive import failed: %s", error)
            self.archive_failed.emit(str(error))
            return
        except Exception as error:
            logger.exception("Archive import failed unexpectedly.")
            self.archive_failed.emit(str(error) or type(error).__name__)
            return
        self.archive_loaded.emit(selection)

    def _on_archive_progress(self, done: int, total: int) -> None:
        if total > 1:
            self.update_status(tr("アーカイブを読み込み中… ({done}/{total})", done=done, total=total))
            self.show_progress(done, total)

    def _on_archive_failed(self, message: str) -> None:
        self._pending_archive_request = None
        self.hide_progress()
        self.set_busy(False)
        QMessageBox.warning(
            self, tr("読み込みエラー"), tr("アーカイブを読み込めませんでした: {error}", error=message)
        )

    def _on_archive_loaded(self, selection: ArchiveSelection) -> None:
        self._last_collect_request = self._pending_archive_request
        self._pending_archive_request = None
        self.display_posts(selection.posts)
        self.set_busy(False)
        self.update_status(
            tr(
                "アーカイブから {count} 件を読み込みました（全 {total} 件、リポスト {reposts} 件と削除済み {deleted} 件は対象外）。",
                count=len(selection.posts),
                total=selection.total,
                reposts=selection.skipped_reposts,
                deleted=selection.skipped_deleted,
            )
        )

    def _start_search(self) -> None:
        if self._busy:
            return
        self._handle_collect()

    def display_posts(self, posts: list[PostRecord]) -> None:
        """Display posts in the table."""
        logger.info("GUI: Received %s posts to display.", len(posts))
        self.table_manager.display_posts(posts)
        if not posts:
            self._set_empty_copy(
                tr("条件に一致するポストはありませんでした"),
                tr("期間やフィルタを広げて、もう一度収集してください。"),
            )
        self.hide_progress()
        self._update_filter_summary(self._last_collect_request)
        self._show_rate_limit()

    def on_collection_progress(self, scanned: int, current: int, total: int) -> None:
        self.update_status(tr("対象を収集中: {scanned} 件走査済み ({current}/{total})", scanned=scanned, current=current, total=total))
        self.show_progress(current, total)



    def _handle_export_following(self) -> None:
        if self._busy:
            return
        self._commit_typed_account(load_settings=False)
        if not self._login_verified:
            QMessageBox.information(self, tr("ログイン確認が必要"), tr("先にブラウザを起動してログインを確認してください。"))
            return

        username = self._normalized_username_input()
        if not USERNAME_PATTERN.fullmatch(username):
            QMessageBox.warning(self, tr("入力エラー"), tr("X アカウントIDを入力してください（英数字とアンダースコア、15文字まで）。"))
            return
        default_path = Path.home() / f"following-{username}-{date.today():%Y%m%d}.csv"
        output_path = ask_export_path(self, tr("フォローリストの保存先"), default_path)
        if output_path is None:
            return

        request = ExportFollowingRequest(
            username=username, output_path=output_path, last_posts=self._load_last_posts()
        )
        try:
            request.validate()
        except ValueError as error:
            QMessageBox.warning(self, tr("入力エラー"), str(error))
            return

        self.set_busy(True)
        self.show_progress(0, 0)
        self.update_status(tr("@{username} のフォローリストを取得しています...", username=username))
        self.export_following_requested.emit(request)

    def on_following_progress(self, count: int) -> None:
        self.update_status(tr("フォローリストを取得中: {count} 件", count=count))

    def on_following_export_finished(self, path: str, count: int) -> None:
        self.set_busy(False)
        if self._show_rate_limit() or not path:
            return
        self.update_status(tr("フォローリスト {count} 件を保存しました: {path}", count=count, path=path))
        QMessageBox.information(self, tr("エクスポート完了"), tr("{count} 件のフォローを保存しました。\n{path}", count=count, path=path))

    def _handle_manage_following(self) -> None:
        if self._busy:
            return
        self._commit_typed_account(load_settings=False)
        if not self._login_verified:
            QMessageBox.information(self, tr("ログイン確認が必要"), tr("先にブラウザを起動してログインを確認してください。"))
            return
        username = self._normalized_username_input()
        if not USERNAME_PATTERN.fullmatch(username):
            QMessageBox.warning(self, tr("入力エラー"), tr("X アカウントIDを入力してください（英数字とアンダースコア、15文字まで）。"))
            return
        self.set_busy(True)
        self.show_progress(0, 0)
        self.update_status(tr("@{username} のフォローリストを取得しています...", username=username))
        self.collect_following_requested.emit(username)

    def _ensure_follow_dialog(self) -> FollowListDialog:
        if self.follow_dialog is None:
            self.follow_dialog = FollowListDialog(self)
            self.follow_dialog.unfollow_requested.connect(self._handle_unfollow)
            self.follow_dialog.last_posts_requested.connect(self._handle_fetch_last_posts)
            self.follow_dialog.stop_requested.connect(self._on_stop_browser_clicked)
        return self.follow_dialog

    def on_following_collected(self, username: str, records: list[FollowRecord], limit_reached: bool) -> None:
        stopped = self._job_stopped()
        dialog = self._ensure_follow_dialog()
        dialog.set_records(username, records, limit_reached)
        dialog.apply_last_posts(self._load_last_posts())
        self.set_busy(False)
        if stopped:
            self._show_rate_limit()
            return
        self.update_status(tr("フォロー {count} 件を取得しました。", count=len(records)))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _deleted_post_store(self) -> DeletedPostStore:
        return DeletedPostStore.for_account(self._current_account)

    def _last_post_store(self) -> LastPostStore:
        return LastPostStore.for_account(self._current_account)

    def _load_last_posts(self) -> dict[str, LastPostEntry]:
        try:
            return self._last_post_store().load()
        except OSError:
            logger.exception("Failed to open the last-post store.")
            return {}

    def _handle_fetch_last_posts(self, records: list[FollowRecord], interval_seconds: float) -> None:
        logger.info("GUI: Last-post fetch requested for %s accounts.", len(records))
        if self._busy:
            return
        if not self._login_verified:
            QMessageBox.information(self, tr("ログイン確認が必要"), tr("現在のアカウントでログインを確認してください。"))
            return
        request = FetchLastPostsRequest(targets=list(records), interval_seconds=interval_seconds)
        try:
            request.validate()
        except ValueError as error:
            QMessageBox.warning(self, tr("入力エラー"), str(error))
            return
        self._requested_last_post_count = len(request.targets)
        self.set_busy(True)
        self.update_status(tr("最終ポスト日を取得しています..."))
        self.fetch_last_posts_requested.emit(request)

    def on_last_post_progress(self, username: str, current: int, total: int) -> None:
        self.update_status(
            tr("最終ポスト日を取得中 ({current}/{total}): @{username}", current=current, total=total, username=username)
        )
        self.show_progress(current, total)

    def on_last_posts_done(self, results: list[LastPostResult]) -> None:
        requested = max(self._requested_last_post_count, len(results))
        succeeded = sum(result.success for result in results)
        save_error = ""
        try:
            entries = self._last_post_store().record(results)
        except OSError as error:
            logger.exception("Failed to save last-post results.")
            save_error = str(error)
            entries = {
                result.username.casefold(): LastPostEntry(result.checked_at, result.last_post_at, result.note)
                for result in results
                if result.success
            }
        if self.follow_dialog is not None:
            self.follow_dialog.apply_last_posts(entries)
        stopped = self._job_stopped()
        self.set_busy(False)
        if save_error:
            QMessageBox.warning(
                self.follow_dialog or self,
                tr("エラー"),
                tr("取得結果を保存できませんでした: {message}", message=save_error),
            )
        self._show_job_result(
            tr("最終ポスト日の取得を中止") if stopped else tr("最終ポスト日の取得完了"),
            succeeded, requested, results, parent=self.follow_dialog, stopped=stopped, show_success=False,
        )

    def _handle_unfollow(self, records: list[FollowRecord], interval_seconds: float) -> None:
        logger.info("GUI: Unfollow requested for %s accounts.", len(records))
        if self._busy:
            return
        if not self._login_verified:
            QMessageBox.information(self, tr("ログイン確認が必要"), tr("現在のアカウントでログインを確認してください。"))
            return
        source_username = self.follow_dialog.source_username if self.follow_dialog is not None else None
        if not self._confirm_account_match(source_username):
            logger.info("GUI: Unfollow cancelled due to account mismatch warning.")
            return
        request = UnfollowRequest(targets=list(records), interval_seconds=interval_seconds)
        try:
            request.validate()
        except ValueError as error:
            QMessageBox.warning(self, tr("入力エラー"), str(error))
            return
        result = QMessageBox.question(
            self.follow_dialog or self,
            tr("確認"),
            tr(
                "{count} 件のフォローを解除します。\n（この操作は元に戻せません）\n"
                "各アカウントの間に {interval} 秒待機します。続行しますか？",
                count=len(records),
                interval=f"{interval_seconds:g}",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if result != QMessageBox.StandardButton.Yes:
            logger.info("GUI: Unfollow cancelled by user.")
            return
        self._submit_unfollow(request, tr("フォロー解除を実行しています..."))

    def _submit_unfollow(self, request: UnfollowRequest, status: str) -> None:
        self._requested_unfollow_count = len(request.targets)
        self.set_busy(True)
        self.update_status(status)
        self.unfollow_requested.emit(request)

    def on_unfollow_progress(self, username: str, current: int, total: int) -> None:
        self.update_status(
            tr("フォロー解除中 ({current}/{total}): @{username}", current=current, total=total, username=username)
        )
        self.show_progress(current, total)

    def on_unfollow_done(self, results: list[UnfollowResult]) -> None:
        requested = max(self._requested_unfollow_count, len(results))
        succeeded = {result.target.username for result in results if result.success}
        if self.follow_dialog is not None:
            self.follow_dialog.remove_usernames(succeeded)
        stopped = self._job_stopped()
        self.set_busy(False)
        try:
            self._last_post_store().remove(succeeded)
        except OSError as error:
            logger.exception("Failed to remove unfollowed accounts from the last-post store.")
            QMessageBox.warning(
                self.follow_dialog or self, tr("エラー"),
                tr("最終ポスト日の記録を削除できませんでした: {message}", message=str(error)),
            )
        self._show_job_result(
            tr("フォロー解除を中止") if stopped else tr("フォロー解除完了"),
            len(succeeded), requested, results, parent=self.follow_dialog, stopped=stopped,
        )

    def _handle_export_posts(self) -> None:
        if self._busy:
            return
        posts = self.table_manager.selected_posts()
        username = self._normalized_username_input() or "posts"
        directory = Path(self.output_dir_input.text().strip()).expanduser() if self.output_dir_input.text().strip() else Path.home()
        default_path = directory / f"posts-{username}-{date.today():%Y%m%d}.csv"
        output_path = save_selected_with_dialog(self, default_path, len(posts), lambda path: write_post_list(path, posts))
        if output_path is not None:
            self.update_status(tr("選択項目 {count} 件を保存しました: {path}", count=len(posts), path=output_path))

    def _clear_posts(self) -> None:
        self.table_manager.clear()

    def _selected_targets(self) -> list[PostActionTarget]:
        return self.table_manager.selected_targets()

    def _handle_toggle_all(self) -> None:
        self.table_manager.toggle_all()

    def _action_retry_policy(self) -> RetryPolicy:
        return RetryPolicy(
            wait_limit_mode=self.action_wait_limit_mode_combo.currentData(),
            ancillary_rate_limit_mode=self.action_ancillary_rate_limit_mode_combo.currentData(),
            traffic_policy=self.action_traffic_policy_combo.currentData(),
            interval_jitter_seconds=self.action_interval_jitter_input.value(),
            max_retries=self.action_max_retries_input.value(),
            initial_delay_seconds=self.action_retry_delay_seconds_input.value(),
            max_delay_seconds=self.action_retry_max_delay_seconds_input.value(),
            max_wait_seconds=self.action_retry_max_wait_seconds_input.value(),
            batch_size=self.action_batch_size_input.value(),
            batch_pause_seconds=self.action_batch_pause_seconds_input.value(),
            max_cooldowns=self.action_max_cooldowns_input.value(),
            cooldown_delay_seconds=self.action_cooldown_delay_seconds_input.value(),
            rate_limit_interval_seconds=self.action_rate_limit_interval_seconds_input.value(),
        )

    def _handle_current_post_delete(self) -> None:
        if self._busy or not self._browser_running or not self._login_verified or not self._last_logged_in_username:
            return
        request = TargetReadRequest(self.target_read_url_input.text().strip(), self._last_logged_in_username)
        try:
            request.validate()
        except ValueError:
            QMessageBox.warning(self, tr("対象投稿の確認"), tr("https://x.com/author/status/123 形式の投稿URLを入力してください。"))
            return
        self._handle_delete(current_target=PostActionTarget(request.url, "post"))

    def _handle_delete(self, *, current_target: PostActionTarget | None = None) -> None:
        if not self.action_enabled_checkbox.isChecked():
            return
        logger.info("GUI: Delete button clicked.")
        if self._busy:
            return
        if not self._login_verified:
            QMessageBox.information(self, tr("ログイン確認が必要"), tr("現在のアカウントでログインを確認してください。"))
            return
        targets = [current_target] if current_target is not None else self._selected_targets()
        if not targets:
            QMessageBox.information(self, tr("情報"), tr("実行対象が選択されていません。"))
            return
        if not self._confirm_account_match():
            logger.info("GUI: Execution cancelled due to account mismatch warning.")
            return

        counts = Counter(target.kind for target in targets)
        operations = {
            "post": tr("ポスト削除 {count} 件", count=counts["post"]),
            "repost": tr("リポスト解除 {count} 件", count=counts["repost"]),
            "like": tr("いいね取り消し {count} 件", count=counts["like"]),
        }
        summary = " / ".join(text for kind, text in operations.items() if counts[kind])

        result = QMessageBox.question(
            self,
            tr("確認"),
            (tr("表示中の同じ一投稿とアカウントを操作前に再照合します。再表示・自動再試行はしません。\n") + targets[0].url + "\n" if len(targets) == 1 and targets[0].kind == "post" else "") + tr(
                "選択された {count} 件の項目に対して、{summary} を実行しますか？\n（この操作は元に戻せません）",
                count=len(targets),
                summary=summary,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if result != QMessageBox.StandardButton.Yes:
            logger.info("GUI: Deletion cancelled by user.")
            return

        request = ExecuteActionsRequest(
            targets=targets,
            interval_seconds=self.delete_interval_input.value(),
            retry_policy=self._action_retry_policy(),
            expected_viewer=self._last_logged_in_username if len(targets) == 1 and targets[0].kind == "post" else None,
            # Only the target-URL field acts on the page already open; checked rows navigate first.
            current_view_only=current_target is not None,
        )
        try:
            request.validate()
        except ValueError as error:
            logger.warning("Execute request validation failed: %s", error)
            QMessageBox.warning(self, tr("入力エラー"), str(error))
            return

        self._submit_delete(request, tr("削除/解除処理を実行しています..."))

    def _submit_delete(self, request: ExecuteActionsRequest, status: str) -> None:
        self._requested_action_count = len(request.targets)
        self.set_busy(True)
        self.update_status(status)
        self._save_settings()
        self.delete_requested.emit(request)

    def on_delete_progress(self, action_label: str, url: str, current: int, total: int) -> None:
        self.update_status(tr("{action}中 ({current}/{total}): {url}", action=action_label, current=current, total=total, url=url))
        self.show_progress(current, total)

    def on_delete_done(self, results: list[PostActionResult]) -> None:
        requested = max(self._requested_action_count, len(results))
        success_count = sum(1 for result in results if result.success)
        save_error = self._record_deleted_posts(results)
        remove_successful_rows(self.table, results)
        if self.table.rowCount() == 0 and success_count > 0:
            self._set_empty_copy(
                tr("選択した項目をすべて処理しました"),
                tr("続けて整理する場合は、条件を指定してもう一度収集してください。"),
            )
        stopped = self._job_stopped()
        self.set_busy(False)
        if save_error:
            QMessageBox.warning(
                self, tr("エラー"), tr("削除済みポストの記録を保存できませんでした: {message}", message=save_error)
            )
        failures = [result for result in results if not result.success]
        if self._show_job_result(
            tr("削除/解除処理を中止") if stopped else tr("削除/解除処理完了"),
            success_count, requested, results, stopped=stopped,
            retryable=any(result.failure_kind == "retryable" for result in failures),
        ):
            self._retry_failed(failures)

    def _show_job_result(
        self, heading: str, succeeded: int, requested: int,
        results: list[PostActionResult] | list[UnfollowResult] | list[LastPostResult], *,
        parent: QWidget | None = None, stopped: bool = False, show_success: bool = True, retryable: bool = False,
    ) -> bool:
        """Summarize a finished job and return whether a safe retry was requested."""
        failures = [result for result in results if not result.success]
        message = tr("{heading}: {success} / {requested} 件成功", heading=heading, success=succeeded, requested=requested)
        notes = [tr("{count} 件失敗", count=len(failures))] if failures else []
        skipped = requested - len(results)
        if skipped > 0:
            notes.append(tr("{count} 件未処理", count=skipped))
        if notes:
            message += tr("（{notes}）", notes=tr("、").join(notes))
        self.update_status(message)
        if stopped:
            self._show_rate_limit(parent)
            held = [result for result in failures if isinstance(result, PostActionResult)
                    and result.failure_kind in {"auth", "ambiguous", "blocked"}]
            if held:
                QMessageBox.warning(parent or self, tr("一部失敗"), format_failures(held))
            return False
        if not failures:
            if show_success:
                QMessageBox.information(parent or self, tr("完了"), message)
            return False
        box = QMessageBox(parent or self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("一部失敗"))
        box.setText(message)
        if retryable:
            box.setInformativeText(tr("詳細を確認してください。安全に再試行できる失敗だけ再試行します。結果不明・認証・恒久エラーは実行記録で保留します。"))
        box.setDetailedText(format_failures(failures))
        retry_button = box.addButton(tr("失敗分だけ再試行"), QMessageBox.ButtonRole.AcceptRole) if retryable else None
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        return retry_button is not None and box.clickedButton() == retry_button

    def _record_deleted_posts(self, results: list[PostActionResult]) -> str:
        """Remember deleted post IDs so archive imports skip them; return the save error, if any."""
        post_ids = [
            extract_post_id(result.target.url)
            for result in results
            if result.success and result.target.kind == "post"
        ]
        if not post_ids:
            return ""
        try:
            self._deleted_post_store().record(post_ids)
        except OSError as error:
            logger.exception("Failed to save deleted post IDs.")
            return str(error)
        return ""

    def _retry_failed(self, failures: list[PostActionResult]) -> None:
        failures = [result for result in failures if result.failure_kind == "retryable"]
        if not failures:
            return
        # Same guards as the delete button: the target field may have changed
        # while the result dialog was open, or the browser may have stopped.
        if self._busy or not self._login_verified or not self.action_enabled_checkbox.isChecked():
            QMessageBox.information(self, tr("ログイン確認が必要"), tr("現在のアカウントでログインを確認してください。"))
            return
        if not self._confirm_account_match():
            logger.info("GUI: Retry cancelled due to account mismatch warning.")
            return
        logger.info("GUI: Retrying %s failed items.", len(failures))
        retry_request = ExecuteActionsRequest(
            resume=True,
            targets=[result.target for result in failures],
            interval_seconds=self.delete_interval_input.value(),
            retry_policy=self._action_retry_policy(),
            expected_viewer=self._last_logged_in_username if len(failures) == 1 and failures[0].target.kind == "post" else None,
        )
        self._submit_delete(retry_request, tr("失敗分を再試行しています..."))

    def closeEvent(self, event: QCloseEvent) -> None:
        question = tr("アプリケーションを終了しますか？")
        if self._busy:
            question = tr("処理中ですがアプリケーションを終了しますか？")

        result = QMessageBox.question(
            self,
            tr("終了"),
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if result == QMessageBox.StandardButton.Yes:
            self._save_settings()
            event.accept()
        else:
            event.ignore()
