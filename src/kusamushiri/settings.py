import contextlib
import math
import shutil
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, TypeVar, cast, overload

from PySide6.QtCore import QSettings

from kusamushiri.i18n import DEFAULT_LANGUAGE, normalize_language, tr
from kusamushiri.models import DEFAULT_ACTION_INTERVAL_SECONDS, RetryPolicy
from kusamushiri.paths import (
    ACCOUNT_PROFILE_PREFIX,
    DEFAULT_ACCOUNT_NAME,
    get_app_data_dir,
    list_saved_accounts,
    normalize_account_name,
)

SettingValue = TypeVar("SettingValue", str, int, float, bool)
_DEFAULT_RETRY_POLICY = RetryPolicy()


@dataclass(frozen=True, slots=True)
class AccountSettings:
    username: str = ""
    search_mode: str = "profile"
    max_posts: int = 50
    media_filter: str = "all"
    post_kind_filter: str = "posts"
    reply_only: bool = False
    min_likes: int = 0
    min_replies: int = 0
    action_interval_seconds: float = DEFAULT_ACTION_INTERVAL_SECONDS
    action_max_retries: int = 3
    action_retry_delay_seconds: float = 60.0
    action_retry_max_delay_seconds: float = 900.0
    action_retry_max_wait_seconds: float = 1800.0
    action_batch_size: int = _DEFAULT_RETRY_POLICY.batch_size
    action_batch_pause_seconds: float = _DEFAULT_RETRY_POLICY.batch_pause_seconds
    action_max_cooldowns: int = _DEFAULT_RETRY_POLICY.max_cooldowns
    action_cooldown_delay_seconds: float = _DEFAULT_RETRY_POLICY.cooldown_delay_seconds
    action_rate_limit_interval_seconds: float = _DEFAULT_RETRY_POLICY.rate_limit_interval_seconds
    action_wait_limit_mode: str = "per-wait"
    action_ancillary_rate_limit_mode: str = "global"
    action_traffic_policy: str = "off"
    action_interval_jitter_seconds: float = 0.0
    action_enabled: bool = True
    archive_path: str = ""
    output_dir: str = ""
    since_date: str | None = None
    until_date: str | None = None
    since_date_enabled: bool = False
    until_date_enabled: bool = False
    older_than_days: int = 0
    older_than_enabled: bool = False
    auto_save_interval_seconds: int = 60
    include_keywords: str = ""
    exclude_keywords: str = ""
    archive_oldest_first: bool = False


_DEFAULT_ACCOUNT_SETTINGS = AccountSettings()
_OPTIONAL_STRING_FIELDS = frozenset({"since_date", "until_date"})
_ACCOUNT_SETTING_FIELDS: tuple[tuple[str, type[str] | type[int] | type[float] | type[bool], object], ...] = tuple(
    (
        field.name,
        str if field.name in _OPTIONAL_STRING_FIELDS else type(getattr(_DEFAULT_ACCOUNT_SETTINGS, field.name)),
        getattr(_DEFAULT_ACCOUNT_SETTINGS, field.name),
    )
    for field in fields(AccountSettings)
)


LEGACY_SETTINGS_SCOPE = ("Unknown Organization", "xposdeleter")


def migrate_legacy_settings(target: QSettings | None = None, legacy: QSettings | None = None) -> bool:
    """Copy settings saved under the pre-rename app name once; the old copy is kept."""
    target = target if target is not None else QSettings()
    legacy = legacy if legacy is not None else QSettings(*LEGACY_SETTINGS_SCOPE)
    if target.allKeys() or not legacy.allKeys():
        return False
    for key in legacy.allKeys():
        target.setValue(key, legacy.value(key))
    target.sync()
    return True


class AccountSettingsManager:
    def __init__(self, settings: QSettings | None = None) -> None:
        self._settings = settings if settings is not None else QSettings()

    def save_account_settings(self, account_name: str, settings: AccountSettings) -> None:
        normalized_account_name = normalize_account_name(account_name)
        prefix = self._account_prefix(normalized_account_name)

        self._settings.setValue("current_account", normalized_account_name)
        for key, _value_type, _default in _ACCOUNT_SETTING_FIELDS:
            value = getattr(settings, key)
            if value is None:
                self._settings.remove(f"{prefix}{key}")
            else:
                self._settings.setValue(f"{prefix}{key}", value)
        self._settings.sync()

    def load_account_settings(self, account_name: str) -> AccountSettings:
        prefix = self._account_prefix(normalize_account_name(account_name))
        values: dict[str, Any] = {}
        for key, value_type, default in _ACCOUNT_SETTING_FIELDS:
            if default is None:
                values[key] = self._account_setting_value(prefix, key, None, str)
            elif value_type is bool:
                values[key] = self._account_setting_value(prefix, key, cast(bool, default), bool)
            elif value_type is int:
                values[key] = self._account_setting_value(prefix, key, cast(int, default), int)
            elif value_type is float:
                values[key] = self._account_setting_value(prefix, key, cast(float, default), float)
            else:
                values[key] = self._account_setting_value(prefix, key, cast(str, default), str)
        return AccountSettings(**values)

    def list_accounts(self) -> list[str]:
        return list_saved_accounts()

    def resolve_account_name(self, account_name: str | None) -> str:
        """Return the existing profile's spelling, so case-insensitive filesystems never alias two names."""
        normalized = normalize_account_name(account_name)
        folded = normalized.casefold()
        for existing in (DEFAULT_ACCOUNT_NAME, *self.list_accounts()):
            if existing.casefold() == folded:
                return existing
        return normalized

    def rename_account(self, old_name: str, new_name: str) -> None:
        old_name = normalize_account_name(old_name)
        if not new_name.strip().removeprefix("@").strip():
            raise ValueError(tr("プロファイル名を入力してください。"))
        if old_name == DEFAULT_ACCOUNT_NAME:
            raise ValueError(tr("default プロファイルの名前は変更できません。"))
        new_name = normalize_account_name(new_name)
        if new_name == old_name:
            return
        folded_new_name = new_name.casefold()
        if folded_new_name == DEFAULT_ACCOUNT_NAME.casefold() or any(
            account.casefold() == folded_new_name and account != old_name for account in self.list_accounts()
        ):
            raise ValueError(tr("同じ名前のプロファイルが既にあります。"))
        source = get_app_data_dir() / f"{ACCOUNT_PROFILE_PREFIX}{old_name}"
        self._ensure_profile_unlocked(source)
        target = source.parent / f"{ACCOUNT_PROFILE_PREFIX}{new_name}"
        # On case-insensitive filesystems "Foo" -> "foo" resolves to the same directory.
        if target.exists() and not (source.exists() and target.samefile(source)):
            raise ValueError(tr("同じ名前のプロファイルが既にあります。"))
        settings = self.load_account_settings(old_name)
        source.rename(target)
        try:
            # Remove before saving so case-insensitive backends keep the new keys.
            self._remove_account_settings(old_name)
            self.save_account_settings(new_name, settings)
            self._raise_on_settings_error()
        except BaseException:
            with contextlib.suppress(OSError):
                self._remove_account_settings(new_name)
                self.save_account_settings(old_name, settings)
            with contextlib.suppress(OSError):
                target.rename(source)
            raise

    def delete_account(self, account_name: str) -> None:
        account_name = normalize_account_name(account_name)
        if account_name.casefold() == DEFAULT_ACCOUNT_NAME.casefold():
            raise ValueError(tr("default プロファイルは削除できません。"))
        profile_dir = get_app_data_dir() / f"{ACCOUNT_PROFILE_PREFIX}{account_name}"
        self._ensure_profile_unlocked(profile_dir)
        # Drop settings first: a failed rmtree then leaves a still-listed profile
        # that can be deleted again, never stale settings for a half-deleted one.
        self._remove_account_settings(account_name)
        self._settings.setValue("current_account", DEFAULT_ACCOUNT_NAME)
        self._settings.sync()
        self._raise_on_settings_error()
        if profile_dir.exists():
            shutil.rmtree(profile_dir)

    def _ensure_profile_unlocked(self, profile_dir: Path) -> None:
        for name in ("action-progress.json.lock", "SingletonLock"):
            lock = profile_dir / name
            if lock.exists() or lock.is_symlink():
                raise ValueError(tr("プロファイルは使用中です。ブラウザと処理を終了してからやり直してください。"))

    def _raise_on_settings_error(self) -> None:
        status = self._settings.status()
        if status != QSettings.Status.NoError:
            raise OSError(tr("設定を保存できませんでした: {status}", status=status.name))

    def _remove_account_settings(self, account_name: str) -> None:
        prefix = self._account_prefix(account_name)
        for field in fields(AccountSettings):
            self._settings.remove(f"{prefix}{field.name}")
        self._settings.sync()

    def get_last_account(self) -> str:
        current_account = self._settings.value("current_account", DEFAULT_ACCOUNT_NAME, type=str)
        return normalize_account_name(
            current_account if isinstance(current_account, str) else DEFAULT_ACCOUNT_NAME
        )

    def get_language(self) -> str:
        language = self._settings.value("language", DEFAULT_LANGUAGE, type=str)
        return normalize_language(language if isinstance(language, str) else None)

    def save_language(self, language: str) -> None:
        self._settings.setValue("language", normalize_language(language))
        self._settings.sync()

    @overload
    def _account_setting_value(
        self,
        prefix: str,
        key: str,
        default: None,
        value_type: type[str],
    ) -> str | None: ...

    @overload
    def _account_setting_value(
        self,
        prefix: str,
        key: str,
        default: SettingValue,
        value_type: type[SettingValue],
    ) -> SettingValue: ...

    def _account_setting_value(
        self,
        prefix: str,
        key: str,
        default: SettingValue | None,
        value_type: type[SettingValue],
    ) -> SettingValue | None:
        account_key = f"{prefix}{key}"
        if not self._settings.contains(account_key):
            account_key = key
        if not self._settings.contains(account_key):
            return default
        try:
            if value_type is bool:
                raw = self._settings.value(account_key)
                if isinstance(raw, bool):
                    return cast(SettingValue, raw)
                if isinstance(raw, str) and raw.strip().lower() in {"true", "false", "1", "0"}:
                    return cast(SettingValue, raw.strip().lower() in {"true", "1"})
                if type(raw) is int and raw in (0, 1):
                    return cast(SettingValue, bool(raw))
                return default
            value = self._settings.value(account_key, default, type=value_type)
        except (TypeError, ValueError, OverflowError):
            return default
        if isinstance(value, float) and not math.isfinite(value):
            return default
        if value is None:
            return default
        if isinstance(value, value_type):
            return value
        return default

    def _account_prefix(self, account_name: str) -> str:
        return f"account_{account_name}_"
