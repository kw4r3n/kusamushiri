import json
import os
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest

from kusamushiri import cli
from kusamushiri.browser import BrowserManager
from kusamushiri.deleted_posts import DeletedPostStore
from kusamushiri.exporting import write_post_list
from kusamushiri.follows import FollowRecord, write_follow_list
from kusamushiri.last_posts import LastPostResult, LastPostStore
from kusamushiri.models import PostActionResult, PostActionTarget, PostRecord


def make_post(post_id: str, kind: str = "post") -> PostRecord:
    return PostRecord(
        id=post_id,
        url=f"https://x.com/alice/status/{post_id}",
        author_username="alice",
        text="=1+1 hello",
        date="2024-01-02",
        likes=3,
        replies=0,
        has_media=False,
        is_reply=False,
        kind=kind,  # type: ignore[arg-type]
    )


class FakeCore:
    """Stands in for XDeleterCore so no browser starts."""

    instances: list["FakeCore"] = []

    rate_limit_status: int | None = None


    def __init__(self, *, headless: bool = False) -> None:
        self.headless = headless
        self.logged_in = True
        self.cancelled = False
        self.collection_limit_reached = False
        self.started_profile: str | None = None
        self.stopped = False
        self.actions: list[PostActionTarget] = []
        self.failing_urls: set[str] = set()
        self.unfollowed: list[str] = []
        FakeCore.instances.append(self)

    def start_browser(self, user_data_dir=None, account_name=None) -> None:
        self.started_profile = account_name

    def prepare_post_action_policy(self, policy) -> None:
        self.prepared_policy = policy

    def go_to_home(self) -> None:
        pass

    def is_logged_in(self) -> bool:
        return self.logged_in

    def get_logged_in_username(self) -> str | None:
        return "alice"

    def stop_browser(self) -> None:
        self.stopped = True

    def request_cancel(self) -> None:
        self.cancelled = True

    def is_cancel_requested(self) -> bool:
        return self.cancelled

    def wait_for_cancel(self, seconds: float) -> bool:
        return self.cancelled

    def search_and_collect_posts(self, request, on_progress=None) -> list[PostRecord]:
        self.request = request
        return [make_post("1"), make_post("2", "repost")]

    def verified_single_post_scope(self, target, expected_viewer, **kwargs):
        self.verified_scope = (target, expected_viewer, kwargs)
        return nullcontext()

    def execute_post_action(self, target: PostActionTarget) -> PostActionResult:
        self.actions.append(target)
        success = target.url not in self.failing_urls
        return PostActionResult(target, "delete", success, None if success else "boom")

    def unfollow_account(self, username: str) -> tuple[bool, str | None]:
        self.unfollowed.append(username)
        return True, None

    def fetch_last_post(self, username: str) -> LastPostResult:
        return LastPostResult(username, "2026-10-01T00:00:00+00:00", "2026-09-30T00:00:00+00:00")


@pytest.fixture
def fake_core(monkeypatch, tmp_path) -> type[FakeCore]:
    FakeCore.instances = []
    monkeypatch.setattr(cli, "XDeleterCore", FakeCore)
    monkeypatch.setattr(cli, "LOGIN_POLL_SECONDS", 0)
    monkeypatch.setattr(cli, "get_account_profile_dir", lambda _name: tmp_path / "profile")
    monkeypatch.setattr(cli.DeletedPostStore, "for_account", lambda _name: DeletedPostStore(tmp_path / "deleted.json"))
    monkeypatch.setattr(cli.LastPostStore, "for_account", lambda _name: LastPostStore(tmp_path / "last.json"))
    return FakeCore


def parse(*argv: str):
    return cli.build_parser().parse_args(argv)


def test_collect_request_forces_profile_mode_for_likes() -> None:
    args = parse("collect", "-o", "out.json", "--kind", "likes", "--mode", "search", "--include", "a, b,a")

    request = cli.build_collect_request(args, "@alice")

    assert request.username == "alice"
    assert request.search_mode == "profile"
    assert request.include_keywords == ("a", "b")
    request.validate()


def test_output_must_be_csv_or_json(capsys) -> None:
    with pytest.raises(SystemExit):
        parse("collect", "-o", "out.txt")
    assert "csv or .json" in capsys.readouterr().err


@pytest.mark.parametrize("suffix", [".json", ".csv"])
def test_post_file_round_trips_into_targets(tmp_path, suffix) -> None:
    path = tmp_path / f"posts{suffix}"
    write_post_list(path, [make_post("1"), make_post("2", "like")])

    targets = cli.post_targets_from_rows(cli.read_rows(path))

    assert targets == [
        PostActionTarget("https://x.com/alice/status/1", "post"),
        PostActionTarget("https://x.com/alice/status/2", "like"),
    ]


def test_post_rows_reject_unknown_kind() -> None:
    with pytest.raises(cli.CliError, match="row 1"):
        cli.post_targets_from_rows([{"url": "https://x.com/a/status/1", "kind": "quote"}])


@pytest.mark.parametrize("suffix", [".json", ".csv"])
def test_follow_file_round_trips_into_records(tmp_path, suffix) -> None:
    path = tmp_path / f"follows{suffix}"
    write_follow_list(path, [FollowRecord("bob", "Bob", "https://x.com/bob", True)])

    records = cli.follow_records_from_rows(cli.read_rows(path))

    assert records == [FollowRecord("bob", "Bob", "https://x.com/bob", True)]


def test_collect_writes_posts_and_passes_headless(fake_core, tmp_path) -> None:
    output = tmp_path / "posts.json"

    code = cli.main(["collect", "--headless", "--profile", "work", "--since", "2024-01-01", "-o", str(output)])

    assert code == 0
    core = fake_core.instances[0]
    assert core.headless is True
    assert core.started_profile == "work"
    assert core.request.username == "alice"  # falls back to the logged-in account
    assert core.stopped
    assert [row["id"] for row in json.loads(output.read_text(encoding="utf-8"))] == ["1", "2"]


def test_commands_fail_when_not_logged_in(fake_core, tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "LOGIN_SETTLE_SECONDS", 0)
    monkeypatch.setattr(FakeCore, "is_logged_in", lambda self: False)

    code = cli.main(["collect", "--profile", "work", "-o", str(tmp_path / "posts.json")])

    assert code == cli.EXIT_FAILURE
    assert "login --profile work" in capsys.readouterr().err
    assert fake_core.instances[0].stopped
    assert not (tmp_path / "posts.json").exists()


def test_login_is_always_headed(fake_core) -> None:
    assert cli.main(["login", "--timeout", "0"]) == 0
    assert fake_core.instances[0].headless is False


def test_login_timeout_reports_the_timeout(fake_core, monkeypatch, capsys) -> None:
    monkeypatch.setattr(FakeCore, "is_logged_in", lambda self: False)

    assert cli.main(["login", "--timeout", "0"]) == cli.EXIT_FAILURE
    assert "0 秒以内" in capsys.readouterr().err


def test_unexpected_errors_print_one_line(fake_core, tmp_path, monkeypatch, capsys) -> None:
    def fail(self, request, on_progress=None):
        raise RuntimeError("page closed")

    monkeypatch.setattr(FakeCore, "search_and_collect_posts", fail)

    assert cli.main(["collect", "-o", str(tmp_path / "posts.json")]) == cli.EXIT_FAILURE
    err = capsys.readouterr().err
    assert "page closed" in err
    assert "Traceback" not in err
    assert fake_core.instances[0].stopped


def test_delete_dry_run_never_starts_browser(fake_core, tmp_path, capsys) -> None:
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1")])

    assert cli.main(["delete", str(path), "--dry-run"]) == 0

    assert fake_core.instances == []
    assert "https://x.com/alice/status/1" in capsys.readouterr().out


def test_delete_requires_confirmation_without_tty(fake_core, tmp_path, monkeypatch) -> None:
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1")])
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))

    assert cli.main(["delete", str(path)]) == cli.EXIT_USAGE
    assert fake_core.instances == []


def test_delete_records_deleted_posts_and_writes_failures(fake_core, tmp_path, monkeypatch) -> None:
    path = tmp_path / "posts.csv"
    failed = tmp_path / "failed.json"
    write_post_list(path, [make_post("1"), make_post("2"), make_post("3", "repost")])
    real_init = FakeCore.__init__

    def init(self, *, headless=False):
        real_init(self, headless=headless)
        self.failing_urls = {"https://x.com/alice/status/2"}

    monkeypatch.setattr(FakeCore, "__init__", init)

    code = cli.main(["delete", str(path), "--yes", "--interval", "0", "--failed-output", str(failed)])

    assert code == cli.EXIT_FAILURE
    assert len(fake_core.instances[0].actions) == 2
    # Permanent failures stop the batch; the remaining row is saved for resume.
    # Only successfully deleted original posts are remembered for archive imports.
    assert DeletedPostStore(tmp_path / "deleted.json").load() == {"1"}
    assert [row["id"] for row in json.loads(failed.read_text(encoding="utf-8"))] == ["2", "3"]


def test_delete_stops_when_cancelled_during_interval(fake_core, tmp_path, monkeypatch) -> None:
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1"), make_post("2")])

    def wait_then_cancel(self, seconds):
        self.cancelled = True
        return True

    monkeypatch.setattr(FakeCore, "wait_for_cancel", wait_then_cancel)

    code = cli.main(["delete", str(path), "--yes"])

    assert code == cli.EXIT_INTERRUPTED
    assert len(fake_core.instances[0].actions) == 1


def test_delete_stops_when_x_rate_limits(fake_core, tmp_path, monkeypatch, capsys) -> None:
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1"), make_post("2")])

    def rate_limited_action(self, target):
        self.actions.append(target)
        self.rate_limit_status = 429
        self.cancelled = True
        return PostActionResult(target, "delete", False, "HTTP 429", "retryable")

    monkeypatch.setattr(FakeCore, "execute_post_action", rate_limited_action)

    code = cli.main(["delete", str(path), "--yes", "--interval", "0"])

    assert code == cli.EXIT_INTERRUPTED
    assert len(fake_core.instances[0].actions) == 1
    assert "HTTP 429" in capsys.readouterr().err


def test_unfollow_skips_mutual_follows(fake_core, tmp_path) -> None:
    path = tmp_path / "follows.json"
    write_follow_list(
        path,
        [FollowRecord("bob", "Bob", "https://x.com/bob", True), FollowRecord("carol", "", "https://x.com/carol", False)],
    )

    assert cli.main(["unfollow", str(path), "--yes", "--interval", "1"]) == 0
    assert fake_core.instances[0].unfollowed == ["carol"]
    assert cli.main(["unfollow", str(path), "--include-mutual", "--yes", "--interval", "1"]) == 0
    assert fake_core.instances[1].unfollowed == ["bob", "carol"]
    with pytest.raises(SystemExit):
        cli.main(["unfollow", str(path), "--yes", "--interval", "0"])


def test_last_posts_records_and_writes_dates(fake_core, tmp_path) -> None:
    path = tmp_path / "follows.json"
    output = tmp_path / "dated.csv"
    write_follow_list(path, [FollowRecord("Bob", "Bob", "https://x.com/bob", False)])

    assert cli.main(["last-posts", str(path), "--interval", "0", "-o", str(output)]) == 0

    assert LastPostStore(tmp_path / "last.json").load()["bob"].last_post_at == "2026-09-30T00:00:00+00:00"
    assert "2026-09-30T00:00:00+00:00" in output.read_text(encoding="utf-8-sig")


def test_archive_selects_posts_without_browser(fake_core, tmp_path) -> None:
    tweets = tmp_path / "tweets.js"
    entries = [
        {"tweet": {"id_str": str(post_id), "created_at": created, "full_text": text, "favorite_count": "0"}}
        for post_id, created, text in [
            (1, "Wed Oct 10 20:19:24 +0000 2018", "old keep"),
            (2, "Wed Oct 10 20:19:24 +0000 2019", "skip me"),
            (3, "Wed Oct 10 20:19:24 +0000 2020", "new keep"),
        ]
    ]
    tweets.write_text(f"window.YTD.tweets.part0 = {json.dumps(entries)}", encoding="utf-8")
    DeletedPostStore(tmp_path / "deleted.json").record(["3"])
    output = tmp_path / "selected.json"

    code = cli.main(["archive", str(tweets), "--user", "alice", "--include", "keep", "--oldest-first", "-o", str(output)])

    assert code == 0
    assert fake_core.instances == []
    assert [row["id"] for row in json.loads(output.read_text(encoding="utf-8"))] == ["1"]


def test_browser_manager_launches_headless(monkeypatch, tmp_path: Path) -> None:
    starter = Mock()
    context = starter.start.return_value.chromium.launch_persistent_context.return_value
    context.pages = [Mock()]
    monkeypatch.setattr("kusamushiri.browser.sync_playwright", lambda: starter)

    BrowserManager(headless=True).start(tmp_path)

    launch = starter.start.return_value.chromium.launch_persistent_context
    assert launch.call_args.kwargs["headless"] is True


class SignInCore(FakeCore):
    """Signed out until a window opens, as on a fresh profile."""

    signed_in = False

    def is_logged_in(self) -> bool:
        if not self.headless:
            SignInCore.signed_in = True
        return SignInCore.signed_in


def write_recipe(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "kusamushiri.toml"
    path.write_text('profile = "work"\noutput_dir = "lists"\n' + text, encoding="utf-8")
    return path


def interactive(monkeypatch, answers: list[str] | None = None, on_ask=None) -> list[str]:
    prompts: list[str] = []
    replies = iter(answers or [])

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        if on_ask is not None:
            on_ask()
        return next(replies)

    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", ask)
    return prompts


def test_run_deletes_only_rows_left_in_the_edited_list(fake_core, tmp_path, monkeypatch) -> None:
    recipe = write_recipe(tmp_path, "[collect]\nkind = 'all'\n[delete]\ninterval = 0\n")

    def drop_repost_row() -> None:
        (list_path,) = (tmp_path / "lists").glob("posts-*.csv")
        lines = list_path.read_text(encoding="utf-8-sig").splitlines()
        list_path.write_text("\n".join(line for line in lines if ",repost," not in line) + "\n", encoding="utf-8-sig")

    prompts = interactive(monkeypatch, ["yes"], on_ask=drop_repost_row)

    assert cli.main(["run", str(recipe)]) == 0

    core = fake_core.instances[0]
    assert core.started_profile == "work"
    assert core.actions == [PostActionTarget("https://x.com/alice/status/1", "post")]
    assert len(prompts) == 1
    assert DeletedPostStore(tmp_path / "deleted.json").load() == {"1"}


def test_run_without_delete_table_only_writes_the_list(fake_core, tmp_path, monkeypatch) -> None:
    prompts = interactive(monkeypatch)

    assert cli.main(["run", str(write_recipe(tmp_path, ""))]) == 0

    assert prompts == []
    assert fake_core.instances[0].actions == []
    assert len(list((tmp_path / "lists").glob("posts-*.csv"))) == 1


def test_run_with_confirm_false_needs_no_terminal(fake_core, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))
    recipe = write_recipe(tmp_path, "headless = true\n[delete]\ninterval = 0\nconfirm = false\n")

    assert cli.main(["run", str(recipe)]) == 0

    assert fake_core.instances[0].headless is True
    assert len(fake_core.instances[0].actions) == 2


def test_run_does_not_delete_after_rate_limited_collection(fake_core, tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))
    recipe = write_recipe(tmp_path, "headless = true\n[delete]\ninterval = 0\nconfirm = false\n")

    def rate_limited_collect(self, request, on_progress=None):
        self.rate_limit_status = 429
        self.cancelled = True
        return [make_post("1")]

    monkeypatch.setattr(FakeCore, "search_and_collect_posts", rate_limited_collect)

    assert cli.main(["run", str(recipe)]) == cli.EXIT_INTERRUPTED
    assert fake_core.instances[0].actions == []
    assert "HTTP 429" in capsys.readouterr().err


def test_run_refuses_confirmation_without_terminal(fake_core, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))

    assert cli.main(["run", str(write_recipe(tmp_path, "[delete]\n"))]) == cli.EXIT_USAGE
    assert fake_core.instances == []


def test_run_answering_no_deletes_nothing(fake_core, tmp_path, monkeypatch) -> None:
    interactive(monkeypatch, [""])

    assert cli.main(["run", str(write_recipe(tmp_path, "[delete]\n"))]) == 0
    assert fake_core.instances[0].actions == []


def test_run_signs_in_with_a_window_before_running_headless(fake_core, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "XDeleterCore", SignInCore)
    monkeypatch.setattr(cli, "LOGIN_SETTLE_SECONDS", 0)
    SignInCore.signed_in = False
    interactive(monkeypatch)

    assert cli.main(["run", str(write_recipe(tmp_path, "headless = true\n"))]) == 0

    assert [core.headless for core in fake_core.instances] == [True, False, True]
    assert all(core.stopped for core in fake_core.instances)


def test_run_reports_invalid_recipe(fake_core, tmp_path, capsys) -> None:
    assert cli.main(["run", str(write_recipe(tmp_path, "[collect]\nexlude = []\n"))]) == cli.EXIT_USAGE
    assert "collect.exlude" in capsys.readouterr().err


def test_no_arguments_without_terminal_prints_help(fake_core, monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))

    assert cli.main([]) == cli.EXIT_USAGE
    assert "usage: kusamushiri-cli" in capsys.readouterr().err


def test_no_arguments_reuses_the_saved_recipe(fake_core, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    write_recipe(tmp_path, "")
    # Pick the saved recipe (default), run it, then the closing "press Enter" prompt.
    prompts = interactive(monkeypatch, ["", "yes", ""])

    assert cli.main([]) == 0

    assert len(prompts) == 3
    assert len(list((tmp_path / "lists").glob("posts-*.csv"))) == 1


def test_no_arguments_keeps_an_unreadable_recipe_unless_asked(fake_core, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    notes = tmp_path / "kusamushiri-notes.toml"
    notes.write_text("title = 'not a recipe'\n", encoding="utf-8")
    # Pick it, decline rebuilding it, then the closing "press Enter" prompt.
    interactive(monkeypatch, ["", "n", ""])

    assert cli.main([]) == 0

    assert notes.read_text(encoding="utf-8") == "title = 'not a recipe'\n"


def test_run_from_archive_opens_the_browser_only_to_delete(fake_core, tmp_path, monkeypatch) -> None:
    entries = [{"tweet": {"id_str": "7", "created_at": "Wed Oct 10 20:19:24 +0000 2018", "full_text": "old"}}]
    (tmp_path / "tweets.js").write_text(f"window.YTD.tweets.part0 = {json.dumps(entries)}", encoding="utf-8")
    interactive(monkeypatch, ["yes"])

    recipe = write_recipe(tmp_path, 'archive = "tweets.js"\n[collect]\nuser = "alice"\n[delete]\ninterval = 0\n')
    assert cli.main(["run", str(recipe)]) == 0

    assert len(fake_core.instances) == 1
    assert [target.url for target in fake_core.instances[0].actions] == ["https://x.com/alice/status/7"]


def test_run_from_archive_without_username_fails_before_browser(fake_core, tmp_path, monkeypatch, capsys) -> None:
    entries = [{"tweet": {"id_str": "7", "created_at": "Wed Oct 10 20:19:24 +0000 2018", "full_text": "old"}}]
    (tmp_path / "tweets.js").write_text(f"window.YTD.tweets.part0 = {json.dumps(entries)}", encoding="utf-8")
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))

    recipe = write_recipe(tmp_path, 'archive = "tweets.js"\n[delete]\ninterval = 0\nconfirm = false\n')
    assert cli.main(["run", str(recipe)]) == cli.EXIT_USAGE
    assert fake_core.instances == []
    err = capsys.readouterr().err
    assert "collect.user" in err and "--user" in err


def test_archive_extract_without_username_keeps_working(fake_core, tmp_path) -> None:
    entries = [{"tweet": {"id_str": "7", "created_at": "Wed Oct 10 20:19:24 +0000 2018", "full_text": "old"}}]
    tweets = tmp_path / "tweets.js"
    tweets.write_text(f"window.YTD.tweets.part0 = {json.dumps(entries)}", encoding="utf-8")
    output = tmp_path / "out.csv"

    assert cli.main(["archive", str(tweets), "-o", str(output)]) == 0
    assert fake_core.instances == []
    assert "https://x.com/i/status/7" in output.read_text(encoding="utf-8-sig")


def test_delete_rejects_fallback_i_status_urls_before_browser(fake_core, tmp_path, capsys) -> None:
    path = tmp_path / "posts.json"
    path.write_text(json.dumps([{"url": "https://x.com/i/status/7", "kind": "post"}]), encoding="utf-8")

    assert cli.main(["delete", str(path), "--yes"]) == cli.EXIT_USAGE
    assert fake_core.instances == []
    assert "--user" in capsys.readouterr().err


def test_execute_post_actions_never_uses_i_as_expected_viewer(fake_core, tmp_path) -> None:
    core = fake_core()
    with pytest.raises(cli.CliError, match="Single-post"):
        cli._execute_post_actions(core, [PostActionTarget("https://x.com/i/status/7", "post")], 0, None)
    assert not hasattr(core, "verified_scope")


@pytest.mark.parametrize(
    ("flags", "expected"),
    [([], ["3"]), (["--order", "newest"], ["3"]), (["--order", "oldest"], ["1"]), (["--oldest-first"], ["1"])],
)
def test_archive_order_picks_newest_or_oldest(fake_core, tmp_path, flags: list[str], expected: list[str]) -> None:
    tweets = tmp_path / "tweets.js"
    entries = [
        {"tweet": {"id_str": str(post_id), "created_at": created, "full_text": "text", "favorite_count": "0"}}
        for post_id, created in [(1, "Wed Oct 10 20:19:24 +0000 2018"), (3, "Wed Oct 10 20:19:24 +0000 2020")]
    ]
    tweets.write_text(f"window.YTD.tweets.part0 = {json.dumps(entries)}", encoding="utf-8")
    output = tmp_path / "selected.json"

    code = cli.main(["archive", str(tweets), "--user", "alice", "--max-posts", "1", *flags, "-o", str(output)])

    assert code == 0
    assert [row["id"] for row in json.loads(output.read_text(encoding="utf-8"))] == expected



def test_delete_retry_options_reach_shared_runner(fake_core, tmp_path, monkeypatch):
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1"), make_post("2")])
    policies = []
    real_run = cli.run_post_actions

    def capture(core, targets, interval, policy, **kwargs):
        policies.append(policy)
        return real_run(core, targets, interval, policy, **kwargs)

    monkeypatch.setattr(cli, "run_post_actions", capture)
    assert cli.main(["delete", str(path), "--yes", "--batch-size", "10", "--batch-pause", "75",
                     "--max-retries", "2", "--retry-delay", "90", "--retry-max-delay", "400",
                     "--retry-max-wait", "800"]) == 0
    assert policies[0].batch_size == 10 and policies[0].batch_pause_seconds == 75
    assert policies[0].max_retries == 2 and policies[0].initial_delay_seconds == 90
    assert policies[0].max_delay_seconds == 400 and policies[0].max_wait_seconds == 800


def test_dry_run_has_no_browser_journal_or_wait(fake_core, tmp_path, monkeypatch):
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1")])
    runner = Mock(side_effect=AssertionError("dry-run must not execute actions"))
    monkeypatch.setattr(cli, "run_post_actions", runner)
    assert cli.main(["delete", str(path), "--dry-run", "--batch-size", "33", "--batch-pause", "60"]) == 0
    assert fake_core.instances == []
    assert not (tmp_path / "profile").exists()
    runner.assert_not_called()


@pytest.mark.parametrize("option, value", [("--max-retries", "-1"), ("--retry-delay", "nan"),
                                         ("--batch-size", "-1"), ("--batch-pause", "-1")])
def test_invalid_retry_option_rejected_before_browser(fake_core, tmp_path, option, value):
    assert cli.main(["delete", str(tmp_path / "missing.json"), "--dry-run", option, value]) == cli.EXIT_USAGE
    assert fake_core.instances == []



@pytest.mark.parametrize("command", ["delete", "run"])
def test_both_delete_and_recipe_help_expose_retry_settings(command):
    parser = cli.build_parser()
    with pytest.raises(SystemExit) as stopped:
        parser.parse_args([command, "--help"])
    assert stopped.value.code == 0
    parsed = parser.parse_args([command, "placeholder", "--batch-size", "33", "--batch-pause", "60",
                                "--max-retries", "3", "--retry-delay", "60", "--retry-max-delay", "900",
                                "--retry-max-wait", "1800"])
    assert cli._retry_policy_from_args(parsed).batch_size == 33


def test_run_retry_overrides_do_not_rewrite_recipe_or_change_other_settings(tmp_path, monkeypatch):
    recipe_path = tmp_path / "cleanup.toml"
    text = "[delete]\ninterval = 0.5\nconfirm = false\nmax_retries = 4\nretry_delay = 75\nretry_max_delay = 600\nretry_max_wait = 2000\nbatch_size = 25\nbatch_pause = 90\n"
    recipe_path.write_text(text)
    received = []
    monkeypatch.setattr(cli, "run_recipe", lambda recipe, **kwargs: received.append(recipe) or 0)
    assert cli.main(["run", str(recipe_path), "--max-retries", "0", "--batch-size", "0", "--batch-pause", "120"]) == 0
    delete = received[0].delete
    assert delete.interval == 0.5 and delete.confirm is False
    assert delete.retry_policy.max_retries == delete.retry_policy.batch_size == 0
    assert delete.retry_policy.batch_pause_seconds == 120
    assert delete.retry_policy.initial_delay_seconds == 75
    assert delete.retry_policy.max_delay_seconds == 600
    assert delete.retry_policy.max_wait_seconds == 2000
    assert recipe_path.read_text() == text


def test_run_without_flags_preserves_saved_retry_policy_and_legacy_defaults(tmp_path, monkeypatch):
    received = []
    monkeypatch.setattr(cli, "run_recipe", lambda recipe, **kwargs: received.append(recipe) or 0)
    recipe_path = tmp_path / "cleanup.toml"
    legacy = "[delete]\ninterval = 0.5\nconfirm = false\n"
    recipe_path.write_text(legacy)
    assert cli.main(["run", str(recipe_path)]) == 0
    delete = received[-1].delete
    assert delete.interval == 0.5 and delete.confirm is False
    assert delete.retry_policy == cli.RetryPolicy()
    assert recipe_path.read_text() == legacy
    custom = legacy + "batch_size = 25\nbatch_pause = 90\nmax_retries = 4\n"
    recipe_path.write_text(custom)
    assert cli.main(["run", str(recipe_path)]) == 0
    assert received[-1].delete.retry_policy.batch_size == 25
    assert received[-1].delete.retry_policy.batch_pause_seconds == 90
    assert received[-1].delete.retry_policy.max_retries == 4
    assert recipe_path.read_text() == custom


def test_run_overrides_cannot_enable_deletion_for_collect_only_recipe(tmp_path, monkeypatch):
    recipe_path = tmp_path / "collect-only.toml"
    recipe_path.write_text("[collect]\nmax_posts = 5\n")
    run = Mock(side_effect=AssertionError("no execution should start"))
    monkeypatch.setattr(cli, "run_recipe", run)
    assert cli.main(["run", str(recipe_path), "--batch-size", "33"]) == cli.EXIT_USAGE
    run.assert_not_called()
    assert "[delete]" not in recipe_path.read_text()


@pytest.mark.parametrize("option, value", [("--max-retries", "-1"), ("--retry-delay", "nan"),
                                         ("--batch-pause", "-1"), ("--retry-max-delay", "30")])
def test_run_invalid_retry_override_stops_before_execution(tmp_path, monkeypatch, option, value):
    recipe_path = tmp_path / "cleanup.toml"
    recipe_path.write_text("[delete]\n")
    run = Mock(side_effect=AssertionError("no execution should start"))
    monkeypatch.setattr(cli, "run_recipe", run)
    assert cli.main(["run", str(recipe_path), option, value]) == cli.EXIT_USAGE
    run.assert_not_called()



def test_dry_run_does_not_migrate_profiles_or_configure_browser(fake_core, tmp_path, monkeypatch):
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1")])
    migrate = Mock(side_effect=AssertionError("dry-run must not migrate profiles"))
    configure = Mock(side_effect=AssertionError("dry-run must not configure the browser"))
    monkeypatch.setattr(cli, "migrate_legacy_app_data", migrate)
    monkeypatch.setattr(cli, "configure_frozen_browser_path", configure)
    assert cli.main(["delete", str(path), "--dry-run"]) == 0
    migrate.assert_not_called()
    configure.assert_not_called()
    assert fake_core.instances == []



@pytest.mark.parametrize("command", ["delete", "run"])
def test_cooldown_and_pacing_flags_are_exposed_for_both_commands(command):
    args = parse(command, "placeholder.json", "--max-cooldowns", "2", "--cooldown-delay", "300", "--rate-limit-interval", "7")
    policy = cli._retry_policy_from_args(args)
    assert policy.max_cooldowns == 2 and policy.cooldown_delay_seconds == 300
    assert policy.rate_limit_interval_seconds == 7


def test_recipe_cooldown_overrides_preserve_file(tmp_path, monkeypatch):
    path = tmp_path / "recipe.toml"
    original = "[delete]\ninterval = 5\nmax_cooldowns = 1\ncooldown_delay = 180\nrate_limit_interval = 6\n"
    path.write_text(original)
    recipes = []
    monkeypatch.setattr(cli, "run_recipe", lambda recipe, **kwargs: recipes.append(recipe) or 0)
    assert cli.main(["run", str(path), "--max-cooldowns", "2", "--cooldown-delay", "300", "--rate-limit-interval", "7"]) == 0
    policy = recipes[0].delete.retry_policy
    assert (policy.max_cooldowns, policy.cooldown_delay_seconds, policy.rate_limit_interval_seconds) == (2, 300, 7)
    assert recipes[0].delete.interval == 5 and path.read_text() == original



def tuning_recipe(tmp_path):
    path = tmp_path / "tuning.toml"
    text = "profile = 'not-inherited'\nheadless = true\n[delete]\ninterval = 8\nconfirm = false\nbatch_size = 20\nbatch_pause = 180\nmax_retries = 2\nretry_delay = 90\nretry_max_delay = 1000\nretry_max_wait = 1700\nmax_cooldowns = 2\ncooldown_delay = 240\nrate_limit_interval = 10\n"
    path.write_text(text)
    return path, text


@pytest.mark.parametrize("override", [False, True])
def test_direct_delete_reads_all_toml_tuning_and_explicit_flags_win(fake_core, tmp_path, monkeypatch, override):
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1"), make_post("2")])
    recipe, text = tuning_recipe(tmp_path)
    calls = []
    real_run = cli.run_post_actions
    def capture(core, targets, interval, policy, **kwargs):
        calls.append((interval, policy))
        return real_run(core, targets, interval, policy, **kwargs)
    monkeypatch.setattr(cli, "run_post_actions", capture)
    args = ["delete", str(path), "--recipe", str(recipe), "--yes"]
    if override:
        args += ["--interval", "0", "--batch-size", "0", "--max-cooldowns", "0", "--rate-limit-interval", "12"]
    assert cli.main(args) == 0
    interval, policy = calls[0]
    assert interval == (0 if override else 8)
    assert policy.batch_size == (0 if override else 20)
    assert policy.max_cooldowns == (0 if override else 2)
    assert policy.rate_limit_interval_seconds == (12 if override else 10)
    assert (policy.batch_pause_seconds, policy.max_retries, policy.initial_delay_seconds) == (180, 2, 90)
    assert (policy.max_delay_seconds, policy.max_wait_seconds, policy.cooldown_delay_seconds) == (1000, 1700, 240)
    assert fake_core.instances[0].started_profile is None and not fake_core.instances[0].headless
    assert recipe.read_text() == text


def test_direct_delete_toml_confirm_false_does_not_disable_confirmation(fake_core, tmp_path, monkeypatch):
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1")])
    recipe, _ = tuning_recipe(tmp_path)
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))
    assert cli.main(["delete", str(path), "--recipe", str(recipe)]) == cli.EXIT_USAGE
    assert fake_core.instances == []


@pytest.mark.parametrize("override", [False, True])
def test_run_toml_reaches_actual_shared_runner_with_interval_override(fake_core, tmp_path, monkeypatch, override):
    recipe, text = tuning_recipe(tmp_path)
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))
    calls = []
    real_run = cli.run_post_actions
    def capture(core, targets, interval, policy, **kwargs):
        calls.append((interval, policy))
        return real_run(core, targets, interval, policy, **kwargs)
    monkeypatch.setattr(cli, "run_post_actions", capture)
    args = ["run", str(recipe)]
    if override:
        args += ["--interval", "10", "--cooldown-delay", "300"]
    assert cli.main(args) == 0
    interval, policy = calls[0]
    assert interval == (10 if override else 8) and policy.cooldown_delay_seconds == (300 if override else 240)
    assert (policy.batch_size, policy.batch_pause_seconds, policy.max_cooldowns) == (20, 180, 2)
    assert (policy.max_retries, policy.initial_delay_seconds, policy.max_delay_seconds, policy.max_wait_seconds,
            policy.rate_limit_interval_seconds) == (2, 90, 1000, 1700, 10)
    assert recipe.read_text() == text


def test_toml_dry_run_never_touches_browser_or_profile_state(fake_core, tmp_path, monkeypatch):
    path = tmp_path / "posts.json"
    write_post_list(path, [make_post("1")])
    recipe, text = tuning_recipe(tmp_path)
    runner = Mock(side_effect=AssertionError("dry-run must not start a job"))
    migration = Mock(side_effect=AssertionError("dry-run must not migrate profiles"))
    monkeypatch.setattr(cli, "run_post_actions", runner)
    monkeypatch.setattr(cli, "migrate_legacy_app_data", migration)
    assert cli.main(["delete", str(path), "--recipe", str(recipe), "--dry-run"]) == 0
    runner.assert_not_called()
    migration.assert_not_called()
    assert fake_core.instances == [] and recipe.read_text() == text


def test_toml_never_overrides_saved_safety_deadline(fake_core, tmp_path, monkeypatch):
    recipe, _ = tuning_recipe(tmp_path)
    state = tmp_path / "profile" / "action-progress.json"
    state.parent.mkdir()
    payload = '{"version":1,"scope":"default","entries":{},"cooldown_until":9999999999}'
    state.write_text(payload)
    args = parse("delete", "placeholder.json", "--recipe", str(recipe), "--retry-max-wait", "2000")
    options = cli._delete_tuning_from_args(args)
    assert options.retry_policy.max_wait_seconds == 2000
    assert state.read_text() == payload


@pytest.mark.parametrize("command", ["run", "delete"])
def test_interval_override_cannot_enable_deletion_in_collect_only_recipe(fake_core, tmp_path, command):
    recipe = tmp_path / "collect-only.toml"
    recipe.write_text("[collect]\nmax_posts = 10\n")
    args = ["run", str(recipe), "--interval", "8"] if command == "run" else ["delete", "placeholder.json", "--recipe", str(recipe), "--interval", "8", "--dry-run"]
    assert cli.main(args) == cli.EXIT_USAGE
    assert fake_core.instances == []


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "true", "-1"])
def test_invalid_toml_interval_rejected_before_execution(fake_core, tmp_path, bad):
    recipe = tmp_path / "invalid.toml"
    recipe.write_text("[delete]\ninterval = " + bad + "\n")
    assert cli.main(["delete", "placeholder.json", "--recipe", str(recipe), "--dry-run"]) == cli.EXIT_USAGE
    assert fake_core.instances == []


def test_state_deadline_is_not_a_recipe_setting(tmp_path):
    from kusamushiri.recipe import RecipeError, load_recipe
    recipe = tmp_path / "invalid.toml"
    recipe.write_text("[delete]\ncooldown_until = 0\n")
    with pytest.raises(RecipeError, match="unknown setting delete.cooldown_until"):
        load_recipe(recipe)


def test_single_post_checks_viewer_and_disables_automatic_retries(fake_core, tmp_path, monkeypatch):
    path = tmp_path / "one.json"
    write_post_list(path, [make_post("9")])
    policies = []
    real_run = cli.run_post_actions

    def capture(core, targets, interval, policy, **kwargs):
        policies.append(policy)
        return real_run(core, targets, interval, policy, **kwargs)

    monkeypatch.setattr(cli, "run_post_actions", capture)
    assert cli.main(["delete", str(path), "--expected-viewer", "alice", "--yes", "--max-retries", "8"]) == 0
    target, viewer, options = fake_core.instances[0].verified_scope
    assert target.url.endswith("/9") and viewer == "alice" and options == {"current_view_only": False}
    assert policies[0].max_retries == policies[0].max_cooldowns == 0


def test_wrong_expected_viewer_is_rejected_before_browser(fake_core, tmp_path):
    path = tmp_path / "one.json"
    write_post_list(path, [make_post("9")])
    assert cli.main(["delete", str(path), "--expected-viewer", "other", "--yes"]) == cli.EXIT_USAGE
    assert not fake_core.instances


def test_rows_with_a_non_numeric_post_id_are_rejected_before_any_action() -> None:
    with pytest.raises(cli.CliError, match="row 2"):
        cli.post_targets_from_rows([{"url": "https://x.com/me/status/1"}, {"url": "https://x.com/me/status/abc"}])


def test_progress_line_is_clipped_to_terminal_display_width(monkeypatch, capsys):
    monkeypatch.setattr("sys.stderr.isatty", lambda: True)
    monkeypatch.setattr(cli.shutil, "get_terminal_size", lambda: os.terminal_size((12, 24)))
    cli._progress("[1/2] ポスト削除 https://x.com")
    cli._end_progress()
    assert capsys.readouterr().err == "\r[1/2] ポス\n"  # 11 cells: wide characters count twice


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://evil.com/alice/status/123",
        "https://x.com.evil.com/alice/status/123",
        "javascript://x.com/alice/status/123",
        "file:///alice/status/123",
        "https://user@x.com/alice/status/123",
        "https://x.com:8443/alice/status/123",
        "https://x.com/alice/status/123abc",
        "https://x.com/alice/status/１２３",
        "https://x.com/alice/likes",
    ],
)
def test_post_targets_reject_non_x_or_malformed_urls(fake_core, tmp_path, bad_url: str) -> None:
    with pytest.raises(cli.CliError, match="row 1") as exc_info:
        cli.post_targets_from_rows([{"url": bad_url}])
    assert exc_info.value.exit_code == cli.EXIT_USAGE

    path = tmp_path / "bad.json"
    path.write_text(json.dumps([{"url": bad_url, "kind": "post"}]), encoding="utf-8")
    assert cli.main(["delete", str(path), "--yes"]) == cli.EXIT_USAGE
    assert fake_core.instances == []
    assert not (tmp_path / "profile").exists()


@pytest.mark.parametrize(
    "good_url",
    [
        "https://x.com/alice/status/123",
        "http://www.x.com/alice/status/123/photo/1?s=20",
        "https://x.com/i/status/123",
    ],
)
def test_post_targets_accept_valid_x_post_urls(good_url: str) -> None:
    assert cli.post_targets_from_rows([{"url": good_url}]) == [PostActionTarget(good_url, "post")]


def test_unwritable_output_paths_fail_before_opening_browser(fake_core, tmp_path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("file", encoding="utf-8")
    bad_output = blocker / "out.csv"

    follows = tmp_path / "follows.json"
    write_follow_list(follows, [FollowRecord("bob", "Bob", "https://x.com/bob", False)])
    posts = tmp_path / "posts.json"
    write_post_list(posts, [make_post("1")])

    assert cli.main(["collect", "-o", str(bad_output)]) != 0
    assert cli.main(["following", "-o", str(bad_output)]) != 0
    assert cli.main(["last-posts", str(follows), "-o", str(bad_output)]) != 0
    assert cli.main(["delete", str(posts), "--yes", "--failed-output", str(bad_output)]) != 0
    assert fake_core.instances == []

    # Missing parent directories are created up front and collection succeeds.
    nested = tmp_path / "nested" / "dir" / "out.json"
    assert cli.main(["collect", "-o", str(nested)]) == 0
    assert nested.is_file()


def test_older_than_cli_option_is_capped_at_36500(capsys) -> None:
    assert parse("collect", "-o", "out.json", "--older-than", "36500").older_than == 36500
    with pytest.raises(SystemExit) as exc_info:
        parse("collect", "-o", "out.json", "--older-than", "36501")
    assert exc_info.value.code == cli.EXIT_USAGE
    assert "36500" in capsys.readouterr().err


def test_read_rows_wraps_csv_errors_in_cli_error(tmp_path) -> None:
    import csv

    path = tmp_path / "broken.csv"
    path.write_text("url,kind\n" + "x" * (csv.field_size_limit() + 1) + ",post\n", encoding="utf-8")
    with pytest.raises(cli.CliError, match="broken.csv"):
        cli.read_rows(path)


def test_report_post_actions_collects_all_string_fields_and_ignores_none_keys(tmp_path) -> None:
    failed_output = tmp_path / "failed.json"
    rows = [
        {"url": "https://x.com/alice/status/1", "kind": "post", None: ["extra"]},
        {"url": "https://x.com/alice/status/2", "kind": "post", "note": "later-key"},
    ]
    results = [PostActionResult(PostActionTarget("https://x.com/alice/status/1", "post"), "delete", False, "boom")]

    code = cli._report_post_actions(results, 2, False, rows, failed_output)

    assert code == cli.EXIT_FAILURE
    written = json.loads(failed_output.read_text(encoding="utf-8"))
    assert written == [
        {"url": "https://x.com/alice/status/1", "kind": "post", "note": None},
        {"url": "https://x.com/alice/status/2", "kind": "post", "note": "later-key"},
    ]


def test_unfollow_requires_confirmation_before_browser_without_tty(fake_core, tmp_path, monkeypatch) -> None:
    path = tmp_path / "follows.json"
    write_follow_list(path, [FollowRecord("carol", "", "https://x.com/carol", False)])
    monkeypatch.setattr("sys.stdin", Mock(isatty=lambda: False))

    assert cli.main(["unfollow", str(path)]) == cli.EXIT_USAGE
    assert fake_core.instances == []


def test_resolve_and_resume_without_journal_fail_without_creating_profile_dir(fake_core, tmp_path, monkeypatch) -> None:
    profile = tmp_path / "missing-profile"
    monkeypatch.setattr(cli, "account_profile_path", lambda _name: profile)
    posts = tmp_path / "posts.json"
    write_post_list(posts, [make_post("1")])

    assert cli.main(["resolve", "--profile", "ghost", "--post-id", "1", "--verified-applied", "--yes"]) == cli.EXIT_USAGE
    assert not profile.exists()

    assert cli.main(["resume", str(posts), "--profile", "ghost", "--expected-viewer", "alice", "--yes"]) == cli.EXIT_USAGE
    assert not profile.exists()
    assert fake_core.instances == []


def test_resolve_and_resume_accept_wal_only_journal(tmp_path, monkeypatch) -> None:
    profile = tmp_path / "wal-only-profile"
    profile.mkdir()
    journal_path = profile / "action-progress.json"
    (profile / "action-progress.json.wal").write_text("", encoding="utf-8")

    class WalStubJournal:
        def __init__(self) -> None:
            self.path = journal_path
            self.entries: dict[str, str] = {"post:1": "inflight"}
            self.viewer: str | None = "alice"
            self.cooldown_until = 0.0
            self.entered = 0

        def __enter__(self) -> "WalStubJournal":
            self.entered += 1
            return self

        def __exit__(self, *_exc: object) -> None:
            pass

        def record(self, _target: PostActionTarget, state: str, *, count_completion: bool = True) -> None:
            self.entries["post:1"] = state

        def record_stop(self, _reason: str) -> None:
            pass

        def wait_before_browser(self, _max_wait: float, _wait: object) -> None:
            pass

    journal = WalStubJournal()
    monkeypatch.setattr(cli, "_profile_journal", lambda _name: journal)

    resolve_args = Mock(profile="wal", kind="post", post_id="1", verified_applied=True, yes=True)
    assert cli.cmd_resolve(resolve_args) == 0
    assert journal.entered == 1
    assert journal.entries["post:1"] == "success"

    resume_args = Mock(profile="wal", expected_viewer="alice")
    cli._prepare_resume(resume_args, [PostActionTarget("https://x.com/alice/status/2", "post")], cli.RetryPolicy())
    assert journal.entered == 2


def test_retry_cli_flags_stay_in_sync_with_shared_recipe_field_table() -> None:
    from kusamushiri.recipe import RETRY_POLICY_FIELDS

    assert [name for name, *_ in cli.RETRY_ARGUMENTS] == [spec.key for spec in RETRY_POLICY_FIELDS]
    args = parse("delete", "placeholder.json", "--wait-limit-mode", "total", "--traffic-policy", "enforce")
    policy = cli._retry_policy_from_args(args)
    assert policy.wait_limit_mode == "total" and policy.traffic_policy == "enforce"
