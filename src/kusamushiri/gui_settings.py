"""Settings and recipe binding/validation helpers for XDeleterWindow."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QDoubleSpinBox

from kusamushiri.i18n import tr
from kusamushiri.models import DEFAULT_ACTION_INTERVAL_SECONDS, CollectRequest, RetryPolicy, parse_keywords
from kusamushiri.recipe import Recipe, RecipeError
from kusamushiri.settings import AccountSettings

if TYPE_CHECKING:
    from kusamushiri.gui import XDeleterWindow


def recipe_to_account_settings(recipe: Recipe, base: AccountSettings) -> tuple[AccountSettings, CollectRequest]:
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
        until_date=(
            (options.until.isoformat() if options.until else "")
            if options.older_than_days is not None
            else (request.until_date.isoformat() if request.until_date else "")
        ),
        since_date_enabled=request.since_date is not None,
        until_date_enabled=(
            (options.until is not None)
            if options.older_than_days is not None
            else (request.until_date is not None)
        ),
        older_than_enabled=options.older_than_days is not None,
        older_than_days=options.older_than_days or 0,
        include_keywords=", ".join(options.include),
        exclude_keywords=", ".join(options.exclude),
        archive_oldest_first=options.oldest_first,
        archive_path=str(recipe.archive_path) if recipe.archive_path is not None else "",
        output_dir=str(recipe.output_path),
        action_enabled=recipe.delete is not None,
        action_interval_seconds=(
            recipe.delete.interval if recipe.delete is not None else DEFAULT_ACTION_INTERVAL_SECONDS
        ),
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
    return settings, request


def validate_recipe_controls(
    window: XDeleterWindow, settings: AccountSettings, recipe: Recipe, request: CollectRequest
) -> None:
    options = recipe.collect
    for text, keywords in ((settings.include_keywords, options.include), (settings.exclude_keywords, options.exclude)):
        if parse_keywords(text) != keywords:
            raise RecipeError(tr("区切り文字を含むキーワードはGUIで読み込めません。TOMLを確認してください。"))
    for value, field in ((request.since_date, window.since_date_input), (request.until_date, window.until_date_input)):
        if value is not None and not field.minimumDate() <= QDate(value.year, value.month, value.day) <= field.maximumDate():
            raise RecipeError(tr("日付がGUIの入力範囲外です。TOMLを確認してください。"))
    numeric_fields = (
        ("max_posts", window.max_posts_input),
        ("min_likes", window.min_likes_input),
        ("min_replies", window.min_replies_input),
        ("older_than_days", window.older_than_days_input),
        ("action_interval_seconds", window.delete_interval_input),
        ("action_max_retries", window.action_max_retries_input),
        ("action_retry_delay_seconds", window.action_retry_delay_seconds_input),
        ("action_retry_max_delay_seconds", window.action_retry_max_delay_seconds_input),
        ("action_retry_max_wait_seconds", window.action_retry_max_wait_seconds_input),
        ("action_batch_size", window.action_batch_size_input),
        ("action_batch_pause_seconds", window.action_batch_pause_seconds_input),
        ("action_max_cooldowns", window.action_max_cooldowns_input),
        ("action_cooldown_delay_seconds", window.action_cooldown_delay_seconds_input),
        ("action_rate_limit_interval_seconds", window.action_rate_limit_interval_seconds_input),
        ("action_interval_jitter_seconds", window.action_interval_jitter_input),
    )
    for key, control in numeric_fields:
        value = getattr(settings, key)
        digits = 12 if isinstance(control, QDoubleSpinBox) else 0
        if not control.minimum() <= value <= control.maximum() or round(value, digits) != value:
            raise RecipeError(
                tr(
                    "{key}={value} はGUIで正確に扱えません（{minimum}〜{maximum}、小数{digits}桁）。",
                    key=key,
                    value=value,
                    minimum=control.minimum(),
                    maximum=control.maximum(),
                    digits=digits,
                )
            )


def apply_account_settings(window: XDeleterWindow, settings: AccountSettings) -> None:
    # Keep imported precision when profiles are saved and reloaded, without padding every value.
    for value, control in (
        (settings.action_interval_seconds, window.delete_interval_input),
        (settings.action_retry_delay_seconds, window.action_retry_delay_seconds_input),
        (settings.action_retry_max_delay_seconds, window.action_retry_max_delay_seconds_input),
        (settings.action_retry_max_wait_seconds, window.action_retry_max_wait_seconds_input),
        (settings.action_batch_pause_seconds, window.action_batch_pause_seconds_input),
        (settings.action_cooldown_delay_seconds, window.action_cooldown_delay_seconds_input),
        (settings.action_rate_limit_interval_seconds, window.action_rate_limit_interval_seconds_input),
        (settings.action_interval_jitter_seconds, window.action_interval_jitter_input),
    ):
        digits = len(f"{value:.12f}".rstrip("0").split(".")[1])
        control.setDecimals(max(1 if control is window.delete_interval_input else 2, digits))
        control.setValue(value)
    window.action_wait_limit_mode_combo.setCurrentText(settings.action_wait_limit_mode)
    window.action_ancillary_rate_limit_mode_combo.setCurrentText(settings.action_ancillary_rate_limit_mode)
    window.action_traffic_policy_combo.setCurrentText(settings.action_traffic_policy)
    window.action_enabled_checkbox.setChecked(settings.action_enabled)
    window.archive_path_input.setText(settings.archive_path)
    window.output_dir_input.setText(settings.output_dir)
    window.username_input.setText(settings.username)
    window._set_combo_current_data(window.mode_combo, settings.search_mode)
    window.max_posts_input.setValue(settings.max_posts)
    window._set_combo_current_data(window.media_filter_combo, settings.media_filter)
    window._set_combo_current_data(window.post_kind_combo, settings.post_kind_filter)
    window.reply_only_checkbox.setChecked(settings.reply_only)
    window.min_likes_input.setValue(settings.min_likes)
    window.min_replies_input.setValue(settings.min_replies)
    window.action_max_retries_input.setValue(settings.action_max_retries)
    window.action_batch_size_input.setValue(settings.action_batch_size)
    window.action_max_cooldowns_input.setValue(settings.action_max_cooldowns)
    window.auto_save_interval_input.setValue(settings.auto_save_interval_seconds)
    window.include_keywords_input.setText(settings.include_keywords)
    window.exclude_keywords_input.setText(settings.exclude_keywords)
    window.archive_oldest_first_checkbox.setChecked(settings.archive_oldest_first)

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
        window.since_date_input.setDate(since_date)
    if until_date.isValid():
        window.until_date_input.setDate(until_date)

    window.since_date_checkbox.setChecked(settings.since_date_enabled)
    window.until_date_checkbox.setChecked(settings.until_date_enabled)
    window.older_than_days_input.setValue(settings.older_than_days)
    window.older_than_checkbox.setChecked(settings.older_than_enabled)
    window._toggle_older_than(window.older_than_checkbox.isChecked())
    window._toggle_since_date(window.since_date_checkbox.isChecked())
    window._toggle_until_date(window.until_date_checkbox.isChecked())
    window._update_details_summary()


def read_account_settings(window: XDeleterWindow) -> AccountSettings:
    return AccountSettings(
        username=window.username_input.text().strip(),
        search_mode=window.mode_combo.currentData(),
        max_posts=window.max_posts_input.value(),
        media_filter=window.media_filter_combo.currentData(),
        post_kind_filter=window.post_kind_combo.currentData(),
        reply_only=window.reply_only_checkbox.isChecked(),
        min_likes=window.min_likes_input.value(),
        min_replies=window.min_replies_input.value(),
        action_wait_limit_mode=window.action_wait_limit_mode_combo.currentData(),
        action_ancillary_rate_limit_mode=window.action_ancillary_rate_limit_mode_combo.currentData(),
        action_traffic_policy=window.action_traffic_policy_combo.currentData(),
        action_interval_jitter_seconds=window.action_interval_jitter_input.value(),
        action_enabled=window.action_enabled_checkbox.isChecked(),
        archive_path=window.archive_path_input.text().strip(),
        output_dir=window.output_dir_input.text().strip(),
        action_interval_seconds=window.delete_interval_input.value(),
        action_max_retries=window.action_max_retries_input.value(),
        action_retry_delay_seconds=window.action_retry_delay_seconds_input.value(),
        action_retry_max_delay_seconds=window.action_retry_max_delay_seconds_input.value(),
        action_retry_max_wait_seconds=window.action_retry_max_wait_seconds_input.value(),
        action_batch_size=window.action_batch_size_input.value(),
        action_batch_pause_seconds=window.action_batch_pause_seconds_input.value(),
        action_max_cooldowns=window.action_max_cooldowns_input.value(),
        action_cooldown_delay_seconds=window.action_cooldown_delay_seconds_input.value(),
        action_rate_limit_interval_seconds=window.action_rate_limit_interval_seconds_input.value(),
        auto_save_interval_seconds=window.auto_save_interval_input.value(),
        since_date=window.since_date_input.date().toString(Qt.DateFormat.ISODate),
        until_date=window.until_date_input.date().toString(Qt.DateFormat.ISODate),
        since_date_enabled=window.since_date_checkbox.isChecked(),
        until_date_enabled=window.until_date_checkbox.isChecked(),
        older_than_days=window.older_than_days_input.value(),
        older_than_enabled=window.older_than_checkbox.isChecked(),
        include_keywords=window.include_keywords_input.text().strip(),
        exclude_keywords=window.exclude_keywords_input.text().strip(),
        archive_oldest_first=window.archive_oldest_first_checkbox.isChecked(),
    )
