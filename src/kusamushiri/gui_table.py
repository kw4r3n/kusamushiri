from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QWidget

from kusamushiri.exporting import EXPORT_SUFFIXES
from kusamushiri.i18n import tr
from kusamushiri.logger import logger
from kusamushiri.models import PostActionTarget, PostRecord
from kusamushiri.parsing import parse_post_date

TEXT_COLUMN = 1
URL_COLUMN = 2
TEXT_COLUMN_MIN_WIDTH = 240
URL_COLUMN_WIDTH = 180
# The check item keeps the full record so checked rows can be exported.
POST_RECORD_ROLE = Qt.ItemDataRole.UserRole + 1
# Date cells sort by their UTC ISO timestamp, not by the displayed local text.
SORT_KEY_ROLE = Qt.ItemDataRole.UserRole + 1


class SortKeyItem(QTableWidgetItem):
    def __lt__(self, other: QTableWidgetItem) -> bool:
        return str(self.data(SORT_KEY_ROLE) or "") < str(other.data(SORT_KEY_ROLE) or "")


@contextmanager
def suspend_table_updates(table: QTableWidget) -> Iterator[None]:
    """Batch table mutations without per-cell signals, repaints, or re-sorting."""
    sorting = table.isSortingEnabled()
    signals_blocked = table.signalsBlocked()
    updates_enabled = table.updatesEnabled()
    table.setSortingEnabled(False)
    table.blockSignals(True)
    table.setUpdatesEnabled(False)
    try:
        yield
    finally:
        table.setSortingEnabled(sorting)
        table.blockSignals(signals_blocked)
        table.setUpdatesEnabled(updates_enabled)


def _post_date_item(raw_date: str) -> SortKeyItem:
    post_date = parse_post_date(raw_date)
    formatted = post_date.isoformat() if post_date is not None else raw_date[:10]
    item = SortKeyItem(formatted)
    sort_key = ""
    if post_date is not None:
        try:
            dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            sort_key = dt.astimezone(UTC).isoformat() if dt.tzinfo is not None else dt.isoformat()
        except (ValueError, OverflowError, OSError):
            sort_key = formatted
    item.setData(SORT_KEY_ROLE, sort_key)
    return item


def ask_export_path(parent: QWidget, title: str, default_path: Path) -> Path | None:
    """Ask where to save a CSV/JSON export; a name without either suffix gets .csv."""
    path_text, _selected_filter = QFileDialog.getSaveFileName(
        parent, title, str(default_path), "CSV (*.csv);;JSON (*.json)"
    )
    if not path_text:
        return None
    output_path = Path(path_text)
    if output_path.suffix.lower() not in EXPORT_SUFFIXES:
        output_path = output_path.with_name(f"{output_path.name}.csv")
    return output_path


def save_selected_with_dialog(
    parent: QWidget, default_path: Path, count: int, write: Callable[[Path], None]
) -> Path | None:
    """Ask for a path, write the checked items and report the result; return the saved path."""
    if count == 0:
        QMessageBox.information(parent, tr("情報"), tr("保存する項目が選択されていません。"))
        return None
    output_path = ask_export_path(parent, tr("選択項目の保存先"), default_path)
    if output_path is None:
        return None
    try:
        write(output_path)
    except OSError as error:
        logger.warning("Export failed: %s", error)
        QMessageBox.warning(parent, tr("保存エラー"), tr("ファイルを保存できませんでした: {error}", error=error))
        return None
    QMessageBox.information(
        parent,
        tr("エクスポート完了"),
        tr("{count} 件の項目を保存しました。\n{path}", count=count, path=output_path),
    )
    return output_path


class PostTableManager(QObject):
    """Manages post table display and selection in XDeleterWindow."""

    def __init__(
        self,
        table: QTableWidget,
        select_all_button: QPushButton | None = None,
        on_status_update: Callable[[str], None] | None = None,
        on_busy: Callable[[bool], None] | None = None,
        on_selection_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.table = table
        self._select_all_button = select_all_button
        self._on_status_update = on_status_update
        self._on_busy = on_busy
        self._on_selection_changed = on_selection_changed
        table.viewport().installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            self.fit_text_column()
        return False

    def fit_text_column(self) -> None:
        # Give the post text the remaining width, but never less than a readable
        # minimum; narrower windows scroll horizontally instead of hiding the text.
        other_width = sum(
            self.table.columnWidth(col)
            for col in range(self.table.columnCount())
            if col != TEXT_COLUMN
        )
        available = self.table.viewport().width() - other_width
        self.table.setColumnWidth(TEXT_COLUMN, max(TEXT_COLUMN_MIN_WIDTH, available))

    def _resize_columns(self) -> None:
        for col in range(self.table.columnCount()):
            if col not in (TEXT_COLUMN, URL_COLUMN):
                self.table.resizeColumnToContents(col)
        # Full URLs stay in the tooltip and preview; the text is what users check.
        if self.table.columnWidth(URL_COLUMN) <= 0:
            self.table.setColumnWidth(URL_COLUMN, URL_COLUMN_WIDTH)
        self.fit_text_column()

    def display_posts(self, posts: list[PostRecord]) -> None:
        """Display posts in the table."""
        self.clear()

        kind_labels = {"post": tr("ポスト"), "repost": tr("リポスト"), "like": tr("いいね済み")}
        with suspend_table_updates(self.table):
            self.table.setRowCount(len(posts))
            for row_index, post in enumerate(posts):
                check_item = QTableWidgetItem()
                check_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                check_item.setCheckState(Qt.CheckState.Checked)
                check_item.setData(
                    Qt.ItemDataRole.UserRole,
                    PostActionTarget(url=post.url, kind=post.kind),
                )
                check_item.setData(POST_RECORD_ROLE, post)
                self.table.setItem(row_index, 0, check_item)

                text_item = QTableWidgetItem(post.text.replace("\n", " "))
                text_item.setToolTip(post.text)
                self.table.setItem(row_index, 1, text_item)

                url_item = QTableWidgetItem(post.url)
                url_item.setToolTip(post.url)
                self.table.setItem(row_index, 2, url_item)

                self.table.setItem(row_index, 3, _post_date_item(post.date))

                kind_item = QTableWidgetItem(kind_labels[post.kind])
                kind_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_index, 4, kind_item)

                likes_item = QTableWidgetItem()
                likes_item.setData(Qt.ItemDataRole.DisplayRole, post.likes)
                likes_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row_index, 5, likes_item)

                replies_item = QTableWidgetItem()
                replies_item.setData(Qt.ItemDataRole.DisplayRole, post.replies)
                replies_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row_index, 6, replies_item)

                media_item = QTableWidgetItem(tr("あり") if post.has_media else "-")
                media_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_index, 7, media_item)

                reply_item = QTableWidgetItem(tr("はい") if post.is_reply else "-")
                reply_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_index, 8, reply_item)

        self._resize_columns()
        self.table.setSortingEnabled(True)
        if self._on_selection_changed:
            self._on_selection_changed()

        if self._on_busy:
            self._on_busy(False)
        if self._on_status_update:
            self._on_status_update(tr("収集完了: {count} 件の対象を取得しました。", count=len(posts)))

    def clear(self) -> None:
        """Clear all rows from the table."""
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setRowCount(0)
        if self._select_all_button is not None:
            self._select_all_button.setEnabled(False)
        if self._on_selection_changed:
            self._on_selection_changed()

    def selected_targets(self) -> list[PostActionTarget]:
        """Get list of checked PostActionTarget items."""
        targets: list[PostActionTarget] = []
        for row_index in range(self.table.rowCount()):
            item = self.table.item(row_index, 0)
            if item is None:
                continue
            if item.checkState() == Qt.CheckState.Checked:
                target = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(target, PostActionTarget):
                    targets.append(target)
        return targets

    def selected_posts(self) -> list[PostRecord]:
        """Get the PostRecord of every checked row, in table order."""
        posts: list[PostRecord] = []
        for row_index in range(self.table.rowCount()):
            item = self.table.item(row_index, 0)
            if item is None or item.checkState() != Qt.CheckState.Checked:
                continue
            post = item.data(POST_RECORD_ROLE)
            if isinstance(post, PostRecord):
                posts.append(post)
        return posts

    def toggle_all(self) -> None:
        """Toggle all checkboxes between checked and unchecked."""
        if self.table.rowCount() == 0:
            return

        all_checked = True
        for row_index in range(self.table.rowCount()):
            item = self.table.item(row_index, 0)
            if item is None or item.checkState() != Qt.CheckState.Checked:
                all_checked = False
                break

        new_state = Qt.CheckState.Unchecked if all_checked else Qt.CheckState.Checked
        with suspend_table_updates(self.table):
            for row_index in range(self.table.rowCount()):
                item = self.table.item(row_index, 0)
                if item is not None:
                    item.setCheckState(new_state)
        if self._on_selection_changed:
            self._on_selection_changed()
