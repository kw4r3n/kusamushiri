import csv
import json
from pathlib import Path

import pytest

from kusamushiri.exporting import POST_CSV_FIELDS, write_post_list, write_records
from kusamushiri.models import PostRecord

POSTS = [
    PostRecord(
        id="1",
        url="https://x.com/alice/status/1",
        author_username="alice",
        text="おはよう 🌱\n二行目",
        date="2026-01-02T03:04:05.000Z",
        likes=3,
        replies=1,
        has_media=True,
        is_reply=False,
        kind="post",
    ),
    PostRecord(
        id="2",
        url="https://x.com/bob/status/2",
        author_username="bob",
        text="=HYPERLINK(\"x\")",
        date="2026-01-01",
        likes=0,
        replies=0,
        has_media=False,
        is_reply=True,
        kind="repost",
    ),
]


def test_write_post_list_csv_is_excel_friendly(tmp_path: Path) -> None:
    path = tmp_path / "posts.csv"
    write_post_list(path, POSTS)

    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.reader(file))
    assert rows == [
        list(POST_CSV_FIELDS),
        ["1", "https://x.com/alice/status/1", "2026-01-02T03:04:05.000Z", "post", "おはよう 🌱\n二行目", "3", "1", "true", "false"],
        ["2", "https://x.com/bob/status/2", "2026-01-01", "repost", "'=HYPERLINK(\"x\")", "0", "0", "false", "true"],
    ]


def test_write_post_list_json_keeps_raw_values(tmp_path: Path) -> None:
    path = tmp_path / "posts.json"
    write_post_list(path, POSTS)

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data[0] == {
        "id": "1",
        "url": "https://x.com/alice/status/1",
        "date": "2026-01-02T03:04:05.000Z",
        "kind": "post",
        "text": "おはよう 🌱\n二行目",
        "likes": 3,
        "replies": 1,
        "has_media": True,
        "is_reply": False,
    }
    assert data[1]["text"] == "=HYPERLINK(\"x\")"
    assert data[1]["kind"] == "repost"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\n=1+1", "'\n=1+1"),
        ("\nplain", "'\nplain"),
        (" =1+1", "' =1+1"),
        ("\t @SUM(A1)", "'\t @SUM(A1)"),
        (" \r\n-2", "' \r\n-2"),
        ("  +cmd", "'  +cmd"),
        ("plain = text", "plain = text"),
        (" plain", " plain"),
    ],
)
def test_csv_neutralizes_formula_variants(tmp_path: Path, text: str, expected: str) -> None:
    path = tmp_path / "out.csv"
    write_records(path, ["text"], [{"text": text}])
    with path.open(encoding="utf-8-sig", newline="") as file:
        assert list(csv.reader(file))[1] == [expected]


def test_write_records_creates_missing_parent_directories(tmp_path: Path) -> None:
    path = tmp_path / "new" / "dir" / "out.json"
    write_records(path, ["a"], [{"a": "é"}])
    assert path.read_text(encoding="utf-8") == '[\n  {\n    "a": "é"\n  }\n]\n'


@pytest.mark.parametrize("name", ["out.csv", "out.json"])
def test_write_records_keeps_old_file_when_writing_fails(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_text("old", encoding="utf-8")
    # The second row fails mid-write: a missing field for CSV, a non-serializable value for JSON.
    rows = [{"a": "ok"}, {"a": object()} if name.endswith(".json") else {"b": 1}]

    with pytest.raises((KeyError, TypeError)):
        write_records(path, ["a"], rows)

    assert path.read_text(encoding="utf-8") == "old"
    assert [item.name for item in tmp_path.iterdir()] == [name]


@pytest.mark.parametrize("name", ["out.csv", "out.json"])
def test_write_records_replaces_atomically_and_cleans_temp_on_replace_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from kusamushiri import exporting

    path = tmp_path / name
    path.write_text("old", encoding="utf-8")

    def fail_replace(_src: str, _dst: Path) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(exporting.os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        write_records(path, ["a"], [{"a": "new"}])

    assert path.read_text(encoding="utf-8") == "old"
    assert [item.name for item in tmp_path.iterdir()] == [name]
