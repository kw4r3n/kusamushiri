"""Operations, retry policy, profile management, and diagnostics dialog builder."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from kusamushiri.i18n import tr

if TYPE_CHECKING:
    from kusamushiri.gui import XDeleterWindow


def build_policy_group(window: XDeleterWindow) -> QGroupBox:
    additional_policy = QGroupBox(tr("待機・通信方式"))
    policy_layout = QGridLayout(additional_policy)
    policy_layout.setVerticalSpacing(4)
    window.action_wait_limit_mode_combo = QComboBox()
    for value in ("per-wait", "total"):
        window.action_wait_limit_mode_combo.addItem(value, userData=value)
    window.action_ancillary_rate_limit_mode_combo = QComboBox()
    for value in ("global", "isolate-known"):
        window.action_ancillary_rate_limit_mode_combo.addItem(value, userData=value)
    window.action_traffic_policy_combo = QComboBox()
    for value in ("off", "report", "enforce"):
        window.action_traffic_policy_combo.addItem(value, userData=value)
    for combo in (window.action_traffic_policy_combo, window.action_ancillary_rate_limit_mode_combo):
        combo.setToolTip(tr("ブラウザ起動前に設定します。変更するにはブラウザを停止してください。"))
    window.action_interval_jitter_input = QDoubleSpinBox()
    window.action_interval_jitter_input.setRange(0.0, 86400.0)
    policy_layout.addWidget(QLabel(tr("待機上限の方式")), 0, 0)
    policy_layout.addWidget(window.action_wait_limit_mode_combo, 0, 1)
    policy_layout.addWidget(QLabel(tr("補助通信の制限方式")), 1, 0)
    policy_layout.addWidget(window.action_ancillary_rate_limit_mode_combo, 1, 1)
    policy_layout.addWidget(QLabel(tr("通信ポリシー")), 2, 0)
    policy_layout.addWidget(window.action_traffic_policy_combo, 2, 1)
    policy_layout.addWidget(QLabel(tr("ランダム追加待機（秒）")), 3, 0)
    policy_layout.addWidget(window.action_interval_jitter_input, 3, 1)
    return additional_policy


def build_ops_dialog(window: XDeleterWindow) -> QDialog:
    dialog = QDialog(window)
    dialog.setWindowTitle(tr("運用設定"))
    dialog.setModal(False)
    dialog.setMinimumWidth(580)
    layout = QVBoxLayout(dialog)
    layout.addWidget(window.retry_settings_widget)
    layout.addWidget(build_policy_group(window))
    profile_group = QGroupBox(tr("プロファイル管理"))
    profile_layout = QHBoxLayout(profile_group)
    profile_layout.addWidget(window.add_profile_button)
    profile_layout.addWidget(window.rename_profile_button)
    profile_layout.addWidget(window.delete_profile_button)
    layout.addWidget(profile_group)
    following = QGroupBox(tr("フォローの整理"))
    following_layout = QVBoxLayout(following)
    following_layout.addWidget(window.manage_following_button)
    following_layout.addWidget(window.export_following_button)
    layout.addWidget(following)
    advanced = QGroupBox(tr("診断・運用設定"))
    advanced_fields = QVBoxLayout(advanced)
    advanced_fields.addWidget(QLabel(tr("表示中の投稿URL")))
    advanced_fields.addWidget(window.target_read_url_input)
    advanced_fields.addWidget(window.menu_diagnostic_button)
    advanced_fields.addWidget(window.current_post_action_button)
    layout.addWidget(advanced)
    layout.addStretch(1)
    return dialog
