"""Write lists of records to CSV (UTF-8 with BOM, for Excel) or JSON."""

import contextlib
import csv
import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path

from kusamushiri.models import PostRecord

EXPORT_SUFFIXES = frozenset({".csv", ".json"})
POST_CSV_FIELDS = ("id", "url", "date", "kind", "text", "likes", "replies", "has_media", "is_reply")
# Leading characters that make spreadsheet apps evaluate a cell as a formula.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
FORMULA_TRIGGERS = ("=", "+", "-", "@")
FORMULA_BLANKS = " \t\r\n"


def _spreadsheet_safe(value: str) -> str:
    unsafe = value.startswith(FORMULA_PREFIXES) or value.lstrip(FORMULA_BLANKS).startswith(FORMULA_TRIGGERS)
    return f"'{value}" if unsafe else value


def _csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _spreadsheet_safe(value)
    return str(value)


def write_records(path: Path, fields: Sequence[str], rows: Sequence[Mapping[str, object]]) -> None:
    """Write rows as CSV or JSON, chosen by the file extension.

    JSON keeps raw values; CSV neutralizes formula-like text and writes booleans as true/false.
    The file is replaced atomically, so a failure keeps any earlier file intact.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_json = path.suffix.lower() == ".json"
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8" if is_json else "utf-8-sig", newline="" if not is_json else None) as file:
            if is_json:
                json.dump([{field: row[field] for field in fields} for row in rows], file, ensure_ascii=False, indent=2)
                file.write("\n")
            else:
                writer = csv.writer(file)
                writer.writerow(fields)
                for row in rows:
                    writer.writerow([_csv_cell(row[field]) for field in fields])
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp_name)
        raise


def write_post_list(path: Path, posts: Sequence[PostRecord]) -> None:
    write_records(path, POST_CSV_FIELDS, [asdict(post) for post in posts])
