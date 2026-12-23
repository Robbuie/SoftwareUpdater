"""The update history window: every attempt, newest first, and the full story
of the selected one, which can be copied."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QPlainTextEdit,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from app.core.history import Entry, details


class HistoryDialog(QDialog):
    def __init__(self, parent, entries: list[Entry]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Update history")
        self.resize(900, 560)
        self._entries = list(reversed(entries))
        layout = QVBoxLayout(self)
        self.failures = QCheckBox("Failures only")
        self.failures.toggled.connect(lambda _on: self._fill())
        layout.addWidget(self.failures)
        self.tree = QTreeWidget()
        self.tree.setProperty("role", "foldertree")
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setHeaderLabels(["When", "Program", "From", "To", "Result"])
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        header = self.tree.header()
        header.setStretchLastSection(False)
        for column, width in ((0, 150), (2, 130), (3, 130), (4, 90)):
            header.resizeSection(column, width)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self.tree.itemSelectionChanged.connect(self._show)
        self.text = QPlainTextEdit()
        self.text.setProperty("role", "passage")
        self.text.setReadOnly(True)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.text)
        split.setSizes([320, 200])
        layout.addWidget(split, 1)
        buttons = QDialogButtonBox()
        self.copy_button = buttons.addButton("Copy details", QDialogButtonBox.ActionRole)
        self.copy_button.clicked.connect(self.copy)
        buttons.addButton("Close", QDialogButtonBox.RejectRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._fill()

    def _fill(self) -> None:
        self.tree.clear()
        for entry in self._entries:
            if entry.ok and self.failures.isChecked():
                continue
            item = QTreeWidgetItem([entry.at, entry.name, entry.before, entry.after,
                                    "Updated" if entry.ok else "Failed"])
            item.setData(0, Qt.UserRole, entry)
            item.setToolTip(4, entry.note)
            self.tree.addTopLevelItem(item)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._show()

    def _show(self) -> None:
        chosen = self.tree.selectedItems()
        self.copy_button.setEnabled(bool(chosen))
        if chosen:
            self.text.setPlainText(self._chosen_text())
        else:
            self.text.setPlainText("" if self.tree.topLevelItemCount() else "Nothing to show.")

    def _chosen_text(self) -> str:
        rows = sorted(self.tree.selectedItems(), key=self.tree.indexOfTopLevelItem)
        return "\n\n".join(details(item.data(0, Qt.UserRole)) for item in rows)

    def copy(self) -> None:
        QApplication.clipboard().setText(self._chosen_text())
