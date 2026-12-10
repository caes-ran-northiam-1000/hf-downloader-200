#!/usr/bin/env python3
"""
Hugging Face Model Downloader - PySide6 GUI

Install:
    pip install PySide6 "huggingface_hub>=0.25"

Run:
    python main.py
"""

import io
import os
import sys
import time
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download
from PySide6.QtCore import QObject, QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from tqdm.auto import tqdm

APP_NAME = "HF Downloader"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def human_size(num: float) -> str:
    if num is None:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0:
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.2f} {unit}"
        num /= 1024.0
    return f"{num:.2f} PB"


def friendly_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if "401" in low or "invalid username or password" in low:
        return msg + "\n\nHint: the access token is missing or invalid."
    if "403" in low or "gated" in low or "access to model" in low:
        return (
            msg
            + "\n\nHint: this repo may be gated. Accept its terms on the "
            "Hugging Face website and use a token with read access."
        )
    if "404" in low or "repository not found" in low:
        return (
            msg
            + "\n\nHint: check the repo ID (e.g. 'org/name'), repo type, "
            "revision, and whether it is private (needs a token)."
        )
    return msg


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------- #
# Workers (run in QThreads)
# --------------------------------------------------------------------------- #
class ListWorker(QObject):
    finished = Signal(list)  # list of (filename, size)
    failed = Signal(str)

    def __init__(self, repo_id, repo_type, revision, token):
        super().__init__()
        self.repo_id = repo_id
        self.repo_type = repo_type
        self.revision = revision or None
        self.token = token or None

    def run(self):
        try:
            api = HfApi(token=self.token)
            info = api.repo_info(
                repo_id=self.repo_id,
                repo_type=self.repo_type,
                revision=self.revision,
                files_metadata=True,
            )
            files = [(s.rfilename, s.size or 0) for s in (info.siblings or [])]
            files.sort(key=lambda x: x[0].lower())
            self.finished.emit(files)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(friendly_error(exc))


class DownloadWorker(QObject):
    progress = Signal(int, str)  # overall percent, status text
    log = Signal(str)
    finished = Signal(str)  # destination folder
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, repo_id, repo_type, revision, token, dest, files):
        super().__init__()
        self.repo_id = repo_id
        self.repo_type = repo_type
        self.revision = revision or None
        self.token = token or None
        self.dest = dest
        self.files = files  # list of (filename, size)
        self._cancel = False

        self._total = sum(s for _, s in files)
        self._done_before = 0
        self._current_name = ""
        self._start = 0.0
        self._start_bytes = 0
        self._last_emit = 0.0

    def cancel(self):
        self._cancel = True

    # -- progress plumbing ------------------------------------------------- #
    def _on_bytes(self, cur: int, file_total: int | None, force=False):
        now = time.time()
        if not force and now - self._last_emit < 0.1:
            return
        self._last_emit = now

        overall_bytes = self._done_before + cur
        if self._total > 0:
            pct = int(min(100, overall_bytes * 100 / self._total))
        else:
            pct = 0
        elapsed = max(now - self._start, 0.001)
        speed = max(overall_bytes - self._start_bytes, 0) / elapsed
        text = (
            f"{self._current_name}  -  {human_size(cur)}"
            f"{' / ' + human_size(file_total) if file_total else ''}"
            f"   |   total {human_size(overall_bytes)} / {human_size(self._total)}"
            f"   |   {human_size(speed)}/s"
        )
        self.progress.emit(pct, text)

    def _make_tqdm(self):
        worker = self

        class GuiTqdm(tqdm):
            def __init__(self, *args, **kwargs):
                kwargs.pop("name", None)
                kwargs["file"] = io.StringIO()  # keep the console quiet
                kwargs["disable"] = False
                super().__init__(*args, **kwargs)
                if self.unit == "B":
                    worker._on_bytes(self.n, self.total, force=True)

            def update(self, n=1):
                if worker._cancel:
                    raise Cancelled()
                result = super().update(n)
                if self.unit == "B":
                    worker._on_bytes(self.n, self.total)
                return result

        return GuiTqdm

    # -- main -------------------------------------------------------------- #
    def run(self):
        try:
            Path(self.dest).mkdir(parents=True, exist_ok=True)
            self._start = time.time()
            tqdm_cls = self._make_tqdm()

            for i, (name, size) in enumerate(self.files, 1):
                if self._cancel:
                    raise Cancelled()
                self._current_name = name
                self.log.emit(f"[{i}/{len(self.files)}] {name} ({human_size(size)})")
                hf_hub_download(
                    repo_id=self.repo_id,
                    filename=name,
                    repo_type=self.repo_type,
                    revision=self.revision,
                    token=self.token,
                    local_dir=self.dest,
                    tqdm_class=tqdm_cls,
                )
                self._done_before += size
                self._on_bytes(0, None, force=True)

            self.progress.emit(100, "Done")
            self.finished.emit(self.dest)
        except Cancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            if self._cancel:
                self.cancelled.emit()
            else:
                self.failed.emit(friendly_error(exc))


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(900, 760)
        self.settings = QSettings("HFDownloaderGUI", "HFDownloader")

        self._thread = None
        self._worker = None

        self._build_ui()
        self._load_settings()

    # -- UI ---------------------------------------------------------------- #
    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        # Repo group
        repo_box = QGroupBox("Repository")
        form = QFormLayout(repo_box)

        self.repo_edit = QLineEdit()
        self.repo_edit.setPlaceholderText("e.g.  Qwen/Qwen2.5-0.5B-Instruct  (or a full huggingface.co URL)")
        self.repo_edit.returnPressed.connect(self.on_list_files)
        form.addRow("Repo ID:", self.repo_edit)

        row = QHBoxLayout()
        self.type_combo = QComboBox()
        self.type_combo.addItems(["model", "dataset", "space"])
        self.rev_edit = QLineEdit()
        self.rev_edit.setPlaceholderText("branch / tag / commit (default: main)")
        row.addWidget(self.type_combo, 1)
        row.addWidget(QLabel("Revision:"))
        row.addWidget(self.rev_edit, 3)
        form.addRow("Type:", row)

        # Token
        token_row = QHBoxLayout()
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText("hf_xxx...  (optional - needed for private / gated repos)")
        self.show_token_btn = QPushButton("Show")
        self.show_token_btn.setCheckable(True)
        self.show_token_btn.toggled.connect(self.on_toggle_token)
        self.test_token_btn = QPushButton("Test")
        self.test_token_btn.clicked.connect(self.on_test_token)
        token_row.addWidget(self.token_edit, 1)
        token_row.addWidget(self.show_token_btn)
        token_row.addWidget(self.test_token_btn)
        form.addRow("Access token:", token_row)

        self.remember_chk = QCheckBox("Remember token on this computer (stored unencrypted)")
        form.addRow("", self.remember_chk)

        # Destination
        dest_row = QHBoxLayout()
        self.dest_edit = QLineEdit()
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self.on_browse)
        dest_row.addWidget(self.dest_edit, 1)
        dest_row.addWidget(browse_btn)
        form.addRow("Save to:", dest_row)

        self.subfolder_chk = QCheckBox("Create a subfolder named after the repo")
        self.subfolder_chk.setChecked(True)
        form.addRow("", self.subfolder_chk)

        layout.addWidget(repo_box)

        # Files group
        files_box = QGroupBox("Files")
        fl = QVBoxLayout(files_box)

        top = QHBoxLayout()
        self.list_btn = QPushButton("List files")
        self.list_btn.clicked.connect(self.on_list_files)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter (e.g. .safetensors, gguf, Q4_K_M)")
        self.filter_edit.textChanged.connect(self.apply_filter)
        self.all_btn = QPushButton("Select visible")
        self.none_btn = QPushButton("Clear all")
        self.all_btn.clicked.connect(lambda: self.set_checked(True))
        self.none_btn.clicked.connect(lambda: self.set_checked(False))
        top.addWidget(self.list_btn)
        top.addWidget(self.filter_edit, 1)
        top.addWidget(self.all_btn)
        top.addWidget(self.none_btn)
        fl.addLayout(top)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File", "Size"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(self.update_selection_label)
        fl.addWidget(self.tree, 1)

        self.sel_label = QLabel("No files listed. Leave the list empty to download the whole repo.")
        fl.addWidget(self.sel_label)
        layout.addWidget(files_box, 1)

        # Controls
        btn_row = QHBoxLayout()
        self.download_btn = QPushButton("Download")
        self.download_btn.setMinimumHeight(36)
        self.download_btn.clicked.connect(self.on_download)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setMinimumHeight(36)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.on_cancel)
        self.open_btn = QPushButton("Open folder")
        self.open_btn.setMinimumHeight(36)
        self.open_btn.clicked.connect(self.on_open_folder)
        btn_row.addWidget(self.download_btn, 2)
        btn_row.addWidget(self.cancel_btn, 1)
        btn_row.addWidget(self.open_btn, 1)
        layout.addLayout(btn_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        layout.addWidget(self.progress)

        self.status_label = QLabel("Ready")
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setFixedHeight(120)
        layout.addWidget(self.log_view)

    # -- Settings ---------------------------------------------------------- #
    def _load_settings(self):
        self.dest_edit.setText(
            self.settings.value("dest", str(Path.home() / "hf_models"))
        )
        remember = self.settings.value("remember", False, type=bool)
        self.remember_chk.setChecked(remember)
        if remember:
            self.token_edit.setText(self.settings.value("token", ""))
        elif os.environ.get("HF_TOKEN"):
            self.token_edit.setText(os.environ["HF_TOKEN"])

    def _save_settings(self):
        self.settings.setValue("dest", self.dest_edit.text().strip())
        self.settings.setValue("remember", self.remember_chk.isChecked())
        if self.remember_chk.isChecked():
            self.settings.setValue("token", self.token_edit.text().strip())
        else:
            self.settings.remove("token")

    def closeEvent(self, event):
        self._save_settings()
        if self._worker is not None and isinstance(self._worker, DownloadWorker):
            self._worker.cancel()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)
        super().closeEvent(event)

    # -- Helpers ----------------------------------------------------------- #
    def log(self, text: str):
        self.log_view.appendPlainText(text)

    def repo_id(self) -> str:
        text = self.repo_edit.text().strip()
        for prefix in (
            "https://huggingface.co/datasets/",
            "https://huggingface.co/spaces/",
            "https://huggingface.co/",
            "http://huggingface.co/",
        ):
            if text.startswith(prefix):
                text = text[len(prefix):]
                if prefix.endswith("datasets/"):
                    self.type_combo.setCurrentText("dataset")
                elif prefix.endswith("spaces/"):
                    self.type_combo.setCurrentText("space")
                # Strip /tree/main, /blob/..., etc.
                parts = text.strip("/").split("/")
                text = "/".join(parts[:2])
                break
        return text.strip("/")

    def set_busy(self, busy: bool, downloading: bool = False):
        self.list_btn.setEnabled(not busy)
        self.download_btn.setEnabled(not busy)
        self.test_token_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(downloading)

    def destination(self, repo_id: str) -> str:
        base = Path(self.dest_edit.text().strip() or ".").expanduser()
        if self.subfolder_chk.isChecked():
            base = base / repo_id.replace("/", "__")
        return str(base)

    def _start_thread(self, worker: QObject):
        self._thread = QThread(self)
        self._worker = worker
        worker.moveToThread(self._thread)
        self._thread.started.connect(worker.run)
        return self._thread

    def _cleanup_thread(self):
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait()
            self._thread.deleteLater()
        if self._worker is not None:
            self._worker.deleteLater()
        self._thread = None
        self._worker = None

    # -- Slots: UI --------------------------------------------------------- #
    def on_toggle_token(self, checked: bool):
        self.token_edit.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)
        self.show_token_btn.setText("Hide" if checked else "Show")

    def on_browse(self):
        start = self.dest_edit.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", start)
        if folder:
            self.dest_edit.setText(folder)

    def on_open_folder(self):
        repo = self.repo_id()
        path = Path(self.destination(repo) if repo else self.dest_edit.text().strip())
        if not path.exists():
            path = Path(self.dest_edit.text().strip() or ".")
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def on_test_token(self):
        token = self.token_edit.text().strip()
        if not token:
            QMessageBox.information(self, APP_NAME, "Enter a token first.")
            return
        try:
            info = HfApi(token=token).whoami()
            name = info.get("name", "unknown")
            self.log(f"Token OK - logged in as: {name}")
            QMessageBox.information(self, APP_NAME, f"Token is valid.\nLogged in as: {name}")
        except Exception as exc:  # noqa: BLE001
            self.log(f"Token test failed: {exc}")
            QMessageBox.warning(self, APP_NAME, f"Token test failed:\n\n{exc}")

    # -- File list --------------------------------------------------------- #
    def on_list_files(self):
        repo = self.repo_id()
        if not repo or "/" not in repo and self.type_combo.currentText() != "model":
            QMessageBox.warning(self, APP_NAME, "Please enter a valid repo ID.")
            return
        if not repo:
            return

        self.set_busy(True)
        self.status_label.setText(f"Fetching file list for {repo} ...")
        self.log(f"Listing files: {repo}")

        worker = ListWorker(
            repo,
            self.type_combo.currentText(),
            self.rev_edit.text().strip(),
            self.token_edit.text().strip(),
        )
        thread = self._start_thread(worker)
        worker.finished.connect(self.on_list_done)
        worker.failed.connect(self.on_list_failed)
        thread.start()

    def on_list_done(self, files: list):
        self._cleanup_thread()
        self.set_busy(False)
        self.tree.blockSignals(True)
        self.tree.clear()
        for name, size in files:
            item = QTreeWidgetItem([name, human_size(size)])
            item.setData(1, Qt.UserRole, size)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Checked)
            item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            self.tree.addTopLevelItem(item)
        self.tree.blockSignals(False)
        self.apply_filter()
        self.update_selection_label()
        self.status_label.setText(f"Found {len(files)} files.")
        self.log(f"Found {len(files)} files.")

    def on_list_failed(self, message: str):
        self._cleanup_thread()
        self.set_busy(False)
        self.status_label.setText("Failed to list files.")
        self.log(f"ERROR: {message}")
        QMessageBox.critical(self, APP_NAME, message)

    def apply_filter(self):
        needle = self.filter_edit.text().strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setHidden(bool(needle) and needle not in item.text(0).lower())

    def set_checked(self, checked: bool):
        state = Qt.Checked if checked else Qt.Unchecked
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if checked and item.isHidden():
                continue
            item.setCheckState(0, state)
        self.tree.blockSignals(False)
        self.update_selection_label()

    def selected_files(self):
        files = []
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.checkState(0) == Qt.Checked:
                files.append((item.text(0), int(item.data(1, Qt.UserRole) or 0)))
        return files

    def update_selection_label(self, *_):
        total_items = self.tree.topLevelItemCount()
        if total_items == 0:
            return
        sel = self.selected_files()
        size = sum(s for _, s in sel)
        self.sel_label.setText(
            f"{len(sel)} of {total_items} files selected  -  {human_size(size)}"
        )

    # -- Download ---------------------------------------------------------- #
    def on_download(self):
        repo = self.repo_id()
        if not repo:
            QMessageBox.warning(self, APP_NAME, "Please enter a repo ID.")
            return
        if not self.dest_edit.text().strip():
            QMessageBox.warning(self, APP_NAME, "Please choose a download folder.")
            return

        # If no list yet, fetch it first and then start downloading.
        if self.tree.topLevelItemCount() == 0:
            self.log("No file list yet - fetching it first...")
            self._download_after_list = True
            self.set_busy(True)
            worker = ListWorker(
                repo,
                self.type_combo.currentText(),
                self.rev_edit.text().strip(),
                self.token_edit.text().strip(),
            )
            thread = self._start_thread(worker)
            worker.finished.connect(self._on_list_then_download)
            worker.failed.connect(self.on_list_failed)
            thread.start()
            return

        self._start_download(repo)

    def _on_list_then_download(self, files: list):
        self.on_list_done(files)
        self._start_download(self.repo_id())

    def _start_download(self, repo: str):
        files = self.selected_files()
        if not files:
            QMessageBox.warning(self, APP_NAME, "No files selected.")
            return

        self._save_settings()
        dest = self.destination(repo)
        self.progress.setValue(0)
        self.set_busy(True, downloading=True)
        self.status_label.setText("Starting download...")
        self.log(f"Downloading {len(files)} file(s) to: {dest}")

        worker = DownloadWorker(
            repo,
            self.type_combo.currentText(),
            self.rev_edit.text().strip(),
            self.token_edit.text().strip(),
            dest,
            files,
        )
        thread = self._start_thread(worker)
        worker.progress.connect(self.on_progress)
        worker.log.connect(self.log)
        worker.finished.connect(self.on_download_done)
        worker.failed.connect(self.on_download_failed)
        worker.cancelled.connect(self.on_download_cancelled)
        thread.start()

    def on_cancel(self):
        if isinstance(self._worker, DownloadWorker):
            self._worker.cancel()
            self.status_label.setText("Cancelling...")
            self.cancel_btn.setEnabled(False)

    def on_progress(self, pct: int, text: str):
        self.progress.setValue(pct)
        self.status_label.setText(text)

    def on_download_done(self, dest: str):
        self._cleanup_thread()
        self.set_busy(False)
        self.progress.setValue(100)
        self.status_label.setText(f"Finished. Saved to {dest}")
        self.log(f"Finished. Saved to {dest}")
        QMessageBox.information(self, APP_NAME, f"Download complete!\n\n{dest}")

    def on_download_failed(self, message: str):
        self._cleanup_thread()
        self.set_busy(False)
        self.status_label.setText("Download failed.")
        self.log(f"ERROR: {message}")
        QMessageBox.critical(self, APP_NAME, message)

    def on_download_cancelled(self):
        self._cleanup_thread()
        self.set_busy(False)
        self.status_label.setText("Cancelled. Partial files can be resumed by downloading again.")
        self.log("Download cancelled.")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()