"""Posts X positively reports as deleted are skipped; anything less certain never is."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from test_retry import ActionLocator, ActionPage, FakeCore, target
from test_traffic_policy import enforced_core

from kusamushiri import actions
from kusamushiri.models import PostActionResult, RetryPolicy
from kusamushiri.progress import ActionJournal
from kusamushiri.retry import run_post_actions

GRAPH = "https://x.com/i/api/graphql/hash/"
FINDER = lambda root, selectors: root.locator(selectors[0])  # noqa: E731


def read(operation="TweetDetail", post_id="1", *, status=200, body=None, method="GET"):
    key = "focalTweetId" if operation == "TweetDetail" else "tweetId"
    url = f"{GRAPH}{operation}?variables=" + json.dumps({key: post_id}).replace(" ", "")
    request = SimpleNamespace(url=url, method=method, resource_type="xhr", timing={"responseEnd": 1}, failure=None)
    payload = json.dumps(body or {}).encode()
    return SimpleNamespace(url=url, status=status, request=request, json=lambda: body,
                           headers={"content-type": "application/json", "content-length": str(len(payload))},
                           body=Mock(return_value=payload))


def error(code=None, message="_Missing: No status found with that ID."):
    item = {"message": message}
    if code is not None:
        item["code"] = code
    return {"errors": [item]}


def focal(item_content, post_id="1"):
    return {"data": {"threaded_conversation_with_injections_v2": {"instructions": [
        {"entries": [{"entryId": f"tweet-{post_id}", "content": {"itemContent": item_content}}]}]}}}


def tombstone(**info):
    return focal({"itemType": "TimelineTombstone", "tombstoneInfo": info})


def unavailable(reason, operation="TweetDetail"):
    result = {"__typename": "TweetUnavailable", "reason": reason}
    if operation == "TweetDetail":
        return focal({"tweet_results": {"result": result}})
    return {"data": {"tweetResult": {"result": result}}}


def run(monkeypatch, responses, *, navigation_status=None, timeout=True, kind="post"):
    page = ActionPage(navigation_status=navigation_status)
    original = page.goto

    def goto(url, *, timeout):
        navigation = original(url, timeout=timeout)
        for response in responses:
            page.emit("response", response)
        return navigation

    page.goto = goto
    if timeout:
        def never(self, **kwargs):
            raise PlaywrightTimeoutError("article never appeared")

        monkeypatch.setattr(ActionLocator, "wait_for", never)
    return page, actions.execute_post_action(page, target(kind=kind), FINDER)


DELETED = [
    [read(status=404)],
    [read(status=410)],
    [read(body=error(144))],
    [read(body=error(34, "Sorry, that page does not exist."))],
    [read(body=error())],
    [read(body=tombstone(type="Deleted"))],
    [read(body=tombstone(richText={"text": "This Post was deleted by the Post author."}))],
    [read(body=tombstone(text={"text": "このポストは作成者によって削除されました"}))],
    [read(body=unavailable("Deleted"))],
    [read("TweetResultByRestId", body=unavailable("Deleted", "TweetResultByRestId"))],
    [read("TweetResultByRestId", body={"data": {"tweetResult": {"result": {
        "__typename": "TweetTombstone", "tombstone": {"type": "Deleted"}}}}})],
]


@pytest.mark.parametrize("navigation_status", [404, 410])
@pytest.mark.parametrize("kind", ["post", "repost", "like"])
def test_navigation_404_is_skipped_for_every_kind(monkeypatch, navigation_status, kind):
    page, result = run(monkeypatch, [], navigation_status=navigation_status, timeout=False, kind=kind)
    assert result.success and result.already_deleted and result.submitted is False and result.error_message is None
    assert not page.clicks and page.handlers == {"request": [], "response": []}


@pytest.mark.parametrize("responses", DELETED)
@pytest.mark.parametrize("kind", ["post", "repost", "like"])
def test_positive_deleted_answer_is_skipped_without_clicking(monkeypatch, responses, kind):
    page, result = run(monkeypatch, responses, kind=kind)
    assert result.success and result.already_deleted and result.submitted is False
    assert not page.clicks and page.handlers == {"request": [], "response": []}


LIVE = {"data": {"threaded_conversation_with_injections_v2": {"instructions": [{"entries": [{
    "entryId": "tweet-1", "content": {"itemContent": {"tweet_results": {"result": {
        "__typename": "Tweet", "rest_id": "1", "legacy": {}}}}}}]}]}}, "errors": error(144)["errors"]}

NOT_DELETED = [
    [read(post_id="999", body=error(144))],
    [read(body=error(179, "Not authorized"))],
    [read(body=error(63, "Suspended"))],
    [read(body=error(88, "Rate limit exceeded"))],
    [read(body=error(89, "Invalid token"))],
    [read(body={"errors": [{"code": 144}, {"code": 88}]})],
    [read(body={"errors": [{"code": True}]})],
    [read(body=tombstone(type="Protected"))],
    [read(body=tombstone(type="Suspended"))],
    [read(body=tombstone(type="Bouncer"))],
    [read(body=tombstone(type="NonCompliant"))],
    [read(body=unavailable("Protected"))],
    [read(body=unavailable("Suspended"))],
    [read(body=unavailable("NsfwLoggedOut"))],
    [read(body=LIVE)],
    [read(body=error(144), method="POST")],
    [read(status=500, body=error(144))],
    [read(body=None)],
]


@pytest.mark.parametrize("responses", NOT_DELETED)
def test_uncertain_or_different_answers_are_never_skipped(monkeypatch, responses):
    page, result = run(monkeypatch, responses)
    assert not result.success and not result.already_deleted and not page.clicks


@pytest.mark.parametrize("status", [401, 403])
def test_auth_refusal_beats_a_deleted_looking_answer(monkeypatch, status):
    refusal = read("UnknownOperation", status=status, body={})
    refusal.url = GRAPH + "UnknownOperation"
    page, result = run(monkeypatch, [read(body=error(144)), refusal])
    assert not result.success and not result.already_deleted and result.failure_kind in {"auth", "blocked"}


def test_deleted_graphql_answer_is_not_read_before_the_body_is_complete(monkeypatch):
    from playwright.sync_api import Request

    unfinished = read(body=error(144))
    unfinished.request = Mock(spec=Request, url=unfinished.url, method="GET", timing={"responseEnd": -1}, failure=None)
    unfinished.json = Mock(side_effect=AssertionError("body must not be read before the response ends"))
    page, result = run(monkeypatch, [unfinished])
    assert not result.already_deleted


def test_batch_skips_a_deleted_post_and_continues(monkeypatch, tmp_path):
    core = FakeCore(monkeypatch)
    core.behavior = lambda item: (
        PostActionResult(item, "delete", True, None, attempts=1, submitted=False, already_deleted=True)
        if item == target(2) else PostActionResult(item, "delete", True, None))
    journal = ActionJournal(tmp_path / "receipts.json", "test")
    seen = []
    results = run_post_actions(core, [target(1), target(2), target(3)], 0, RetryPolicy(), journal=journal,
                               on_result=seen.append, on_status=lambda text: None)
    assert [r.success for r in results] == [True, True, True] and core.calls == [target(1), target(2), target(3)]
    assert journal.entries[journal.key(target(2))] == "success" and journal.completed_since_pause == 2
    assert [r.target for r in seen if r.already_deleted] == [target(2)]


def test_enforce_skips_a_deleted_post_instead_of_blocking(monkeypatch, tmp_path):
    core, page, traffic, _ = enforced_core()
    original = page.goto

    def goto(url, *, timeout):
        navigation = original(url, timeout=timeout)
        page.emit("response", read(post_id=url.rsplit("/", 1)[-1], body=error(144)))
        return navigation

    page.goto = goto
    monkeypatch.setattr(ActionLocator, "wait_for", Mock(side_effect=PlaywrightTimeoutError("never")))
    journal = ActionJournal(tmp_path / "receipts.json", "synthetic")
    results = run_post_actions(core, [target(1), target(2)], 0, RetryPolicy(traffic_policy="enforce"), journal=journal,
                               wait_for_cancel=lambda seconds: False)
    assert len(results) == 2 and all(r.success and r.already_deleted for r in results) and not page.clicks
    assert core.last_action_batch_summary["stop_reason"] == "completed"
    assert core.last_action_batch_summary["skipped"] == 2 and journal.completed_since_pause == 0


def test_unrelated_subrequest_404_with_429_stays_deferred(monkeypatch):
    unrelated = SimpleNamespace(
        url="https://api.x.com/1.1/unrelated/missing.json",
        status=404,
        request=SimpleNamespace(url="https://api.x.com/1.1/unrelated/missing.json", method="GET", resource_type="xhr"),
        headers={},
    )
    limited = SimpleNamespace(
        url=GRAPH + "HomeTimeline",
        status=429,
        request=SimpleNamespace(url=GRAPH + "HomeTimeline", method="GET", resource_type="xhr"),
        headers={"retry-after": "60"},
    )
    _, result = run(monkeypatch, [unrelated, limited])
    assert not result.success and result.deferred and result.failure_kind == "retryable"


def test_unrelated_subrequest_404_with_timeout_stays_retryable(monkeypatch):
    unrelated = SimpleNamespace(
        url="https://x.com/i/api/graphql/hash/ViewerBadgeCounts",
        status=404,
        request=SimpleNamespace(url="https://x.com/i/api/graphql/hash/ViewerBadgeCounts", method="GET", resource_type="xhr"),
        headers={},
    )
    _, result = run(monkeypatch, [unrelated])
    assert not result.success and not result.deferred and result.failure_kind == "retryable"


def test_target_404_alongside_rate_limit_prefers_deferral_over_permanent(monkeypatch):
    limited = SimpleNamespace(
        url=GRAPH + "TweetDetail",
        status=429,
        request=SimpleNamespace(url=GRAPH + "TweetDetail", method="GET", resource_type="xhr"),
        headers={"retry-after": "60"},
    )
    _, result = run(monkeypatch, [limited, read(status=404)])
    assert not result.success and not result.already_deleted
    assert result.deferred and result.failure_kind == "retryable"
