"""Saved cleanup recipes for `kusamushiri-cli run`, and the wizard that writes them.

A recipe is a small TOML file: top-level browser settings, a [collect] table with the same
filters as the app, and an optional [delete] table. Without [delete] a run only writes the list.
"""

import json
import math
import os
import stat
import tempfile
import tomllib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Final, TypeVar, cast

from kusamushiri.i18n import tr
from kusamushiri.models import (
    DEFAULT_ACTION_INTERVAL_SECONDS,
    CollectRequest,
    MediaFilter,
    PostKindFilter,
    RetryPolicy,
    SearchMode,
    parse_keywords,
)
from kusamushiri.paths import list_saved_accounts

DEFAULT_RECIPE_NAME: Final = "kusamushiri.toml"
DEFAULT_OUTPUT_DIR: Final = "kusamushiri-lists"
DEFAULT_MAX_POSTS: Final = 50
MAX_OLDER_THAN_DAYS: Final = 36500
POST_KIND_FILTERS: Final = ("posts", "reposts", "all", "likes")
SEARCH_MODES: Final = ("profile", "search")
MEDIA_FILTERS: Final = ("all", "with_media", "without_media")
ARCHIVE_ORDERS: Final = ("newest", "oldest")

_Value = TypeVar("_Value")


class RecipeError(ValueError):
    """The recipe file is missing, unreadable or has an invalid value."""


@dataclass(frozen=True, slots=True)
class CollectOptions:
    """The app's post filters, shared by the subcommands and recipes."""

    user: str | None = None
    kind: PostKindFilter = "posts"
    mode: SearchMode = "profile"
    media: MediaFilter = "all"
    replies_only: bool = False
    min_likes: int = 0
    min_replies: int = 0
    since: date | None = None
    until: date | None = None
    older_than_days: int | None = None
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    max_posts: int = DEFAULT_MAX_POSTS
    oldest_first: bool = False

    def effective_until(self, today: date) -> date | None:
        if self.older_than_days is None:
            return self.until
        # "Older than N days" excludes the day exactly N days ago; until is inclusive.
        try:
            cutoff = today - timedelta(days=self.older_than_days + 1)
        except OverflowError:
            cutoff = date.min if self.older_than_days >= 0 else date.max
        return cutoff if self.until is None else min(self.until, cutoff)

    def to_request(self, username: str, today: date | None = None) -> CollectRequest:
        return CollectRequest(
            username=username.strip().removeprefix("@"),
            max_posts=self.max_posts,
            media_filter=self.media,
            is_reply=self.replies_only,
            min_likes=self.min_likes,
            min_replies=self.min_replies,
            # Likes are listed only on the profile's likes timeline, never via search.
            search_mode="profile" if self.kind == "likes" else self.mode,
            post_kind_filter=self.kind,
            since_date=self.since,
            until_date=self.effective_until(today or date.today()),
            include_keywords=self.include,
            exclude_keywords=self.exclude,
        )


@dataclass(frozen=True, slots=True)
class DeleteOptions:
    interval: float = DEFAULT_ACTION_INTERVAL_SECONDS
    confirm: bool = True
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)


@dataclass(frozen=True, slots=True)
class RetryPolicyField:
    key: str
    attribute: str
    kind: type[int] | type[float] | type[str]
    recipe_note: str
    cli_help: str
    choices: tuple[str, ...] | None = None


RETRY_POLICY_FIELDS: Final[tuple[RetryPolicyField, ...]] = (
    RetryPolicyField(
        "max_retries",
        "max_retries",
        int,
        "additional safe action retries per item (0..20)",
        "additional safe action retries per item (0..20); unsent rate-limit deferrals do not count",
    ),
    RetryPolicyField(
        "retry_delay",
        "initial_delay_seconds",
        float,
        "local retry backoff seconds; 0 disables; server deadline remains",
        "local safe-retry backoff start in seconds; 0 disables; server deadlines remain",
    ),
    RetryPolicyField(
        "retry_max_delay",
        "max_delay_seconds",
        float,
        "local backoff/cooldown cap; 0 disables local delay, never Retry-After",
        "local backoff/cooldown cap in seconds; 0 disables local delays, never server deadlines",
    ),
    RetryPolicyField(
        "retry_max_wait",
        "max_wait_seconds",
        float,
        "one required wait cap; 0 stops with deadline retained; total mode is legacy cumulative",
        "maximum seconds for ONE required wait; 0 stops with deadline retained; total mode restores cumulative budget",
    ),
    RetryPolicyField(
        "wait_limit_mode",
        "wait_limit_mode",
        str,
        "per-wait (default) / total (legacy cumulative budget)",
        "per-wait: compare each required wait with --retry-max-wait; total: legacy cumulative budget",
        choices=("per-wait", "total"),
    ),
    RetryPolicyField(
        "batch_size",
        "batch_size",
        int,
        "new confirmed successes; 0 disables proactive pauses",
        "confirmed new successes between proactive pauses (0 disables)",
    ),
    RetryPolicyField(
        "batch_pause",
        "batch_pause_seconds",
        float,
        "proactive pause seconds; 0 disables",
        "proactive pause in seconds; 0 disables, independent of server deadlines",
    ),
    RetryPolicyField(
        "max_cooldowns",
        "max_cooldowns",
        int,
        "fallback cooldowns across the batch; server-directed waits exempt in per-wait mode; 0 disables all (0..20)",
        "fallback cooldown limit (0..20); per-wait mode exempts server-directed waits; 0 disables all automatic cooldowns",
    ),
    RetryPolicyField(
        "cooldown_delay",
        "cooldown_delay_seconds",
        float,
        "fallback cooldown seconds; 0 stops if server deadline is absent",
        "fallback cooldown in seconds when server supplies no future deadline; 0 stops instead of retrying",
    ),
    RetryPolicyField(
        "rate_limit_interval",
        "rate_limit_interval_seconds",
        float,
        "post-limit item interval floor in seconds; 0 disables this floor",
        "post-limit item interval floor in seconds; 0 disables this floor",
    ),
    RetryPolicyField(
        "interval_jitter",
        "interval_jitter_seconds",
        float,
        "random 0..N seconds added to each item interval; 0 disables",
        "random 0..N seconds added to fixed item interval; 0 disables",
    ),
    RetryPolicyField(
        "ancillary_rate_limit_mode",
        "ancillary_rate_limit_mode",
        str,
        "global / isolate-known; known GETs only",
        "global (safe default) or isolate-known: quarantine exact ViewerBadgeCounts/CreatorStudioTabBarItemQuery/account settings/fleetline GETs; "
        "requires a new service-worker-blocked routed context; otherwise global fallback; CLI overrides TOML",
        choices=("global", "isolate-known"),
    ),
    RetryPolicyField(
        "traffic_policy",
        "traffic_policy",
        str,
        "off / report / enforce; post-action allowlist",
        "post-action traffic allowlist: off (default), report (record decisions only) or enforce "
        "(abort unlisted requests; stops and holds an item on any unsent failure); CLI overrides TOML",
        choices=("off", "report", "enforce"),
    ),
)
DELETE_ADVANCED_FIELDS = tuple(
    (spec.key, spec.attribute, spec.kind, spec.recipe_note) for spec in RETRY_POLICY_FIELDS
)
DELETE_KEYS = frozenset({"interval", "confirm", *(spec.key for spec in RETRY_POLICY_FIELDS)})


@dataclass(frozen=True, slots=True)
class Recipe:
    path: Path
    profile: str | None = None
    headless: bool = False
    output_dir: str = DEFAULT_OUTPUT_DIR
    archive: str | None = None
    collect: CollectOptions = field(default_factory=CollectOptions)
    delete: DeleteOptions | None = None
    explicit_delete_keys: frozenset[str] = field(default_factory=frozenset, compare=False, repr=False)

    def resolve(self, relative: str) -> Path:
        """Paths in a recipe are relative to the recipe file, not the working directory."""
        path = Path(relative).expanduser()
        return path if path.is_absolute() else self.path.parent / path

    @property
    def output_path(self) -> Path:
        return self.resolve(self.output_dir)

    @property
    def archive_path(self) -> Path | None:
        return None if self.archive is None else self.resolve(self.archive)


def _check(table: Mapping[str, object], key: str, kind: type[_Value], where: str) -> _Value | None:
    if key not in table:
        return None
    value = table[key]
    # bool is a subclass of int; keep `true` out of number fields.
    if isinstance(value, bool) and kind is not bool:
        raise RecipeError(f"{where}{key}: expected {kind.__name__}")
    if kind is float and isinstance(value, int):
        value = float(value)
    if not isinstance(value, kind):
        raise RecipeError(f"{where}{key}: expected {kind.__name__}")
    return cast(_Value, value)


def _choice(table: Mapping[str, object], key: str, choices: tuple[str, ...], default: str) -> str:
    value = _check(table, key, str, "collect.") or default
    if value not in choices:
        raise RecipeError(f"collect.{key}: must be one of {', '.join(choices)}")
    return value


def _date(table: Mapping[str, object], key: str) -> date | None:
    value = table.get(key)
    if value is None or value == "":
        return None
    # tomllib returns bare dates as date; quoted ones arrive as text.
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise RecipeError(f"collect.{key}: use YYYY-MM-DD")


def _keywords(table: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = table.get(key)
    if value is None:
        return ()
    if isinstance(value, str):
        return parse_keywords(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        # Each list item is one keyword; re-splitting "New York, NY" would also match "NY".
        return tuple(dict.fromkeys(keyword for item in value if (keyword := item.strip())))
    raise RecipeError(f"collect.{key}: expected a list of strings")


def _non_negative(value: _Value | None, where: str) -> _Value | None:
    if isinstance(value, float) and not math.isfinite(value):
        raise RecipeError(f"{where}: must be finite")
    if isinstance(value, (int, float)) and value < 0:
        raise RecipeError(f"{where}: must be 0 or greater")
    return value


def _reject_unknown(table: Mapping[str, object], allowed: set[str], where: str) -> None:
    # A misspelled filter would otherwise be ignored and widen what gets deleted.
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise RecipeError(f"unknown setting {where}{unknown[0]}")


def _table(data: Mapping[str, object], key: str) -> Mapping[str, object] | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise RecipeError(f"[{key}] must be a table")
    return value


def parse_recipe(data: Mapping[str, object], path: Path) -> Recipe:
    _reject_unknown(data, {"profile", "headless", "output_dir", "archive", "collect", "delete"}, "")
    collect_table = _table(data, "collect") or {}
    # `oldest_first` is the older spelling of `order`, kept so saved recipes still load.
    _reject_unknown(collect_table, {*CollectOptions.__dataclass_fields__, "order"}, "collect.")
    max_posts = _check(collect_table, "max_posts", int, "collect.")
    if max_posts is not None and max_posts < 1:
        raise RecipeError("collect.max_posts: must be 1 or greater")
    legacy_oldest_first = _check(collect_table, "oldest_first", bool, "collect.")
    order = _choice(collect_table, "order", ARCHIVE_ORDERS, "oldest" if legacy_oldest_first else "newest")
    if legacy_oldest_first is not None and legacy_oldest_first != (order == "oldest"):
        raise RecipeError("collect.order: conflicts with collect.oldest_first; keep only order")
    older_than_days = _non_negative(
        _check(collect_table, "older_than_days", int, "collect."), "collect.older_than_days"
    )
    if older_than_days is not None and older_than_days > MAX_OLDER_THAN_DAYS:
        raise RecipeError(f"collect.older_than_days: must be {MAX_OLDER_THAN_DAYS} or less")
    collect = CollectOptions(
        user=_check(collect_table, "user", str, "collect.") or None,
        kind=_choice(collect_table, "kind", POST_KIND_FILTERS, "posts"),  # type: ignore[arg-type]
        mode=_choice(collect_table, "mode", SEARCH_MODES, "profile"),  # type: ignore[arg-type]
        media=_choice(collect_table, "media", MEDIA_FILTERS, "all"),  # type: ignore[arg-type]
        replies_only=bool(_check(collect_table, "replies_only", bool, "collect.")),
        min_likes=_non_negative(_check(collect_table, "min_likes", int, "collect."), "collect.min_likes") or 0,
        min_replies=_non_negative(_check(collect_table, "min_replies", int, "collect."), "collect.min_replies") or 0,
        since=_date(collect_table, "since"),
        until=_date(collect_table, "until"),
        older_than_days=older_than_days,
        include=_keywords(collect_table, "include"),
        exclude=_keywords(collect_table, "exclude"),
        max_posts=max_posts or DEFAULT_MAX_POSTS,
        oldest_first=order == "oldest",
    )

    delete: DeleteOptions | None = None
    delete_table = _table(data, "delete")
    if delete_table is not None:
        _reject_unknown(delete_table, set(DELETE_KEYS), "delete.")
        defaults = RetryPolicy()
        retry_values = {}
        for key, attribute, kind, _note in DELETE_ADVANCED_FIELDS:
            value = _check(delete_table, key, kind, "delete.")
            retry_values[attribute] = getattr(defaults, attribute) if value is None else value
        retry_policy = RetryPolicy(**retry_values)
        try:
            retry_policy.validate()
        except ValueError as error:
            raise RecipeError(f"delete: {error}") from error
        interval = _non_negative(_check(delete_table, "interval", float, "delete."), "delete.interval")
        confirm = _check(delete_table, "confirm", bool, "delete.")
        delete = DeleteOptions(
            interval=DEFAULT_ACTION_INTERVAL_SECONDS if interval is None else interval,
            confirm=True if confirm is None else confirm,
            retry_policy=retry_policy,
        )

    return Recipe(
        path=path,
        profile=_check(data, "profile", str, "") or None,
        headless=bool(_check(data, "headless", bool, "")),
        output_dir=_check(data, "output_dir", str, "") or DEFAULT_OUTPUT_DIR,
        archive=_check(data, "archive", str, "") or None,
        collect=collect,
        delete=delete,
        explicit_delete_keys=frozenset(delete_table) if delete_table is not None else frozenset(),
    )


def load_recipe(path: Path) -> Recipe:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise RecipeError(f"{path}: file not found") from error
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise RecipeError(f"{path}: {error}") from error
    try:
        return parse_recipe(data, path.resolve())
    except RecipeError as error:
        raise RecipeError(f"{path}: {error}") from error


def _toml(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, date):
        return json.dumps(value.isoformat())
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml(item) for item in value) + "]"
    # A JSON string literal is a valid TOML basic string.
    return json.dumps(str(value), ensure_ascii=False)


def _line(key: str, value: object, note: str = "", example: str = "") -> str:
    """One `key = value` line; an unset value becomes a commented-out example."""
    line = f"# {key} = {example}" if value is None else f"{key} = {_toml(value)}"
    return f"{line}  # {note}" if note else line


def format_recipe(recipe: Recipe) -> str:
    collect = recipe.collect
    lines = [
        "# kusamushiri-cli run <this file>",
        _line("profile", recipe.profile, example='"main"'),
        _line("headless", recipe.headless),
        _line("output_dir", recipe.output_dir),
        _line("archive", recipe.archive, "read posts from an X data archive", '"twitter-archive.zip"'),
        "",
        "[collect]",
        _line("user", collect.user, "default: the logged-in account", '"your_id"'),
        _line("kind", collect.kind, "posts / reposts / all / likes"),
        _line("mode", collect.mode, "profile / search"),
        _line("media", collect.media, "all / with_media / without_media"),
        _line("replies_only", collect.replies_only),
        _line("min_likes", collect.min_likes),
        _line("min_replies", collect.min_replies),
        _line("since", collect.since, example='"2020-01-01"'),
        _line("until", collect.until, example='"2020-12-31"'),
        _line("older_than_days", collect.older_than_days, example="30"),
        _line("include", list(collect.include)),
        _line("exclude", list(collect.exclude)),
        _line("max_posts", collect.max_posts),
        _line("order", "oldest" if collect.oldest_first else "newest", "newest / oldest (archive only)"),
    ]
    if recipe.delete is None:
        lines += ["", "# Add a [delete] table to delete the collected posts:", "# [delete]", f"# interval = {DEFAULT_ACTION_INTERVAL_SECONDS:g}"]
    else:
        lines += [
            "",
            "[delete]",
            _line("interval", recipe.delete.interval, "fixed seconds between items; 0 disables; optional jitter is added"),
            _line("confirm", recipe.delete.confirm, "false runs without asking"),
            "# Advanced values are optional; omitted values keep built-in safety defaults.",
        ]
        defaults = RetryPolicy()
        for key, attribute, _kind, note in DELETE_ADVANCED_FIELDS:
            value = getattr(recipe.delete.retry_policy, attribute)
            if key in recipe.explicit_delete_keys or value != getattr(defaults, attribute):
                lines.append(_line(key, value, note))
    return "\n".join(lines) + "\n"


def save_recipe(recipe: Recipe) -> None:
    recipe.path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(recipe.path.stat().st_mode) if recipe.path.exists() else 0o600
        with _staged_recipe(recipe.path, format_recipe(recipe).encode("utf-8"), mode) as temporary:
            os.replace(temporary, recipe.path)
    except (OSError, UnicodeError) as error:
        raise RecipeError(f"{recipe.path}: {error}") from error


@contextmanager
def _staged_recipe(path: Path, contents: bytes, mode: int) -> Iterator[Path]:
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            os.chmod(temporary, mode)
            file.write(contents)
            file.flush()
            os.fsync(file.fileno())
        yield temporary
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


Ask = Callable[[str], str]


def _ask_text(ask: Ask, prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    answer = ask(f"{prompt}{suffix}: ").strip()
    return answer or default


def _ask_yes_no(ask: Ask, prompt: str, default: bool) -> bool:
    while True:
        answer = ask(f"{prompt} [{'Y/n' if default else 'y/N'}]: ").strip().casefold()
        if not answer:
            return default
        if answer in {"y", "yes"}:
            return True
        if answer in {"n", "no"}:
            return False


def _ask_number(ask: Ask, prompt: str, default: _Value | None, parse: Callable[[str], _Value]) -> _Value | None:
    while True:
        answer = _ask_text(ask, prompt, "" if default is None else str(default))
        if not answer:
            return None
        try:
            value = parse(answer)
        except ValueError:
            print(tr("数値を入力してください。"))
            continue
        if isinstance(value, (int, float)) and (not math.isfinite(value) or value < 0):
            print(tr("0 以上で入力してください。"))
            continue
        return value


def _ask_choice(ask: Ask, prompt: str, choices: list[tuple[str, str]], default: str) -> str:
    print(prompt)
    for number, (_value, label) in enumerate(choices, start=1):
        print(f"  {number}) {label}")
    default_number = next(number for number, (value, _) in enumerate(choices, start=1) if value == default)
    while True:
        answer = _ask_text(ask, tr("番号"), str(default_number))
        if answer.isdigit() and 1 <= int(answer) <= len(choices):
            return choices[int(answer) - 1][0]


def find_recipes(directory: Path) -> list[Path]:
    """Return the saved recipes (kusamushiri*.toml) in `directory`, the default one first."""
    paths = sorted(path for path in directory.glob("kusamushiri*.toml") if path.is_file())
    return sorted(paths, key=lambda path: path.name != DEFAULT_RECIPE_NAME)


_INVALID_NAME_CHARACTERS: Final = set('<>:"/\\|?*')


def recipe_path_for(directory: Path, name: str) -> Path | None:
    """Map a short name like "likes" to kusamushiri-likes.toml; None if it cannot be a file name."""
    name = name.strip()
    if name.casefold().endswith(".toml"):
        name = name[: -len(".toml")].strip()
    invalid = _INVALID_NAME_CHARACTERS & set(name) or not name.isprintable()
    if not name or name.startswith(".") or invalid:
        return None
    if name == DEFAULT_RECIPE_NAME.removesuffix(".toml") or name.startswith("kusamushiri-"):
        return directory / f"{name}.toml"
    return directory / f"kusamushiri-{name}.toml"


def _ask_new_recipe_path(directory: Path, ask: Ask) -> Path:
    while True:
        name = _ask_text(ask, tr("新しい設定の名前（例: likes → kusamushiri-likes.toml）"))
        path = recipe_path_for(directory, name)
        if path is None:
            print(tr("ファイル名に使える名前を入力してください。"))
        elif path.exists():
            print(tr("{name} は既にあります。別の名前を入力してください。", name=path.name))
        else:
            return path


def choose_recipe_path(directory: Path, ask: Ask = input) -> Path:
    """Let the user pick a saved recipe or name a new one; the path does not exist for a new one."""
    paths = find_recipes(directory)
    if not paths:
        return directory / DEFAULT_RECIPE_NAME
    new = ""
    choice = _ask_choice(
        ask,
        tr("どの設定を使いますか？"),
        [*((str(path), path.name) for path in paths), (new, tr("新しい設定を作る"))],
        str(paths[0]),
    )
    return Path(choice) if choice != new else _ask_new_recipe_path(directory, ask)


def run_wizard(path: Path, ask: Ask = input) -> Recipe:
    """Ask for the usual settings, save them to `path`, and return the recipe."""
    print(tr("質問に答えると、掃除の設定ファイルを作ります。空欄で Enter を押すと [ ] 内の値を使います。"))
    saved = list_saved_accounts()
    if saved:
        print(tr("保存済みのプロファイル: {names}", names=", ".join(saved)))
    profile = _ask_text(ask, tr("プロファイル名"), saved[0] if saved else "main")

    source = _ask_choice(
        ask,
        tr("ポストをどこから集めますか？"),
        [("x", tr("X で検索する")), ("archive", tr("X のデータのアーカイブから読む"))],
        "x",
    )
    archive: str | None = None
    kind: PostKindFilter = "posts"
    oldest_first = False
    if source == "archive":
        while not archive:
            archive = _ask_text(ask, tr("アーカイブ (.zip またはフォルダ) のパス")).strip("\"'") or None
        oldest_first = (
            _ask_choice(
                ask,
                tr("どの順に集めて削除しますか？"),
                [("oldest", tr("古い順")), ("newest", tr("新しい順"))],
                "oldest",
            )
            == "oldest"
        )
    else:
        kind = _ask_choice(  # type: ignore[assignment]
            ask,
            tr("対象"),
            [
                ("posts", tr("通常ポスト")),
                ("reposts", tr("リポスト")),
                ("all", tr("通常ポスト + リポスト")),
                ("likes", tr("いいね")),
            ],
            "posts",
        )
    # 0 means no date limit.
    older_than_days = _ask_number(ask, tr("何日より前のポストを対象にしますか（0 で期間指定なし）"), 30, int) or None
    include = parse_keywords(_ask_text(ask, tr("含むキーワード（カンマ区切り、空欄で指定なし）")))
    exclude = parse_keywords(_ask_text(ask, tr("除外キーワード（残したいポストを守ります）")))
    max_posts = _ask_number(ask, tr("1 回に集める上限件数"), DEFAULT_MAX_POSTS, int) or DEFAULT_MAX_POSTS

    delete: DeleteOptions | None = None
    if _ask_yes_no(ask, tr("集めたポストを削除/解除まで行いますか？（実行前に毎回確認します）"), True):
        interval = _ask_number(ask, tr("削除/解除の間隔（秒）"), DEFAULT_ACTION_INTERVAL_SECONDS, float)
        delete = DeleteOptions(interval=DEFAULT_ACTION_INTERVAL_SECONDS if interval is None else interval)
    headless = _ask_yes_no(ask, tr("ブラウザのウィンドウを表示せずに実行しますか？"), False)

    recipe = Recipe(
        path=path.resolve(),
        profile=profile or None,
        headless=headless,
        archive=archive,
        collect=replace(
            CollectOptions(),
            kind=kind,
            older_than_days=older_than_days,
            include=include,
            exclude=exclude,
            max_posts=max_posts,
            oldest_first=oldest_first,
        ),
        delete=delete,
    )
    save_recipe(recipe)
    print(tr("設定を {path} に保存しました。テキストエディタで編集できます。", path=recipe.path))
    return recipe
