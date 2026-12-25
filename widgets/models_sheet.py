"""Download and delete the models that recognise speech without the internet."""
from __future__ import annotations

import sys
import weakref
from importlib.util import find_spec

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout

from memory.config_manager import get_offline_stt_model, save_offline_stt_model
from theme import C
from widgets.sheet import Sheet
from widgets.ui_kit import card, label, push, set_kind

_MODEL_DOWNLOADS = set()
_MODEL_DOWNLOAD_CLEANUP_REGISTERED = False

# What each model is good for, in place of its technical description, and the package that runs it.
_USES = {
    "vosk-small-en": ("English, quick", "Follows along while you speak. The best choice for a small PC.", "vosk"),
    "whisper-tiny": ("Many languages", "Understands a sentence once you have finished it.", "faster_whisper"),
    "whisper-base": ("Many languages, more exact", "Needs more memory and answers a little later.", "faster_whisper"),
}


def _cancel_model_downloads():
    for thread in tuple(_MODEL_DOWNLOADS):
        thread.cancel_token.cancel()


def _finish_model_downloads():
    """Interpreter-exit cleanup, after the GUI closes; never terminate workers."""
    _cancel_model_downloads()
    for thread in tuple(_MODEL_DOWNLOADS):
        thread.wait()
        _MODEL_DOWNLOADS.discard(thread)


class _ModelDownloadThread(QThread):
    progress = pyqtSignal(str, int, int, int)  # (model_key, downloaded_bytes, total_bytes, percent)
    finished = pyqtSignal(str, bool, str)      # (model_key, success, message)

    def __init__(self, manager, model_key: str, cancel_token):
        # A closing sheet must not destroy a still-running native QThread.
        # The explicit registry owns it until completion/interpreter shutdown.
        super().__init__(None)
        self.manager = manager
        self.model_key = model_key
        self.cancel_token = cancel_token

    def run(self):
        try:
            ok = self.manager.download_model(
                self.model_key, cancel_token=self.cancel_token,
                progress_cb=lambda done, total, percent: self.progress.emit(self.model_key, done, total, percent))
            message = "" if ok else "Cancelled." if self.cancel_token.is_cancelled() else "The download did not finish."
            self.finished.emit(self.model_key, bool(ok), message)
        except Exception as error:
            self.finished.emit(self.model_key, False, str(error))


class OfflineModelsOverlay(Sheet):
    chosen = pyqtSignal()  # another model recognises speech from now on
    _OW = 540

    def __init__(self, parent=None, loaded=None):
        """`loaded(key, success, message)` is called after a download, even when this is closed by then."""
        from core.offline_fallback import ModelManager
        super().__init__(parent, "Offline voice and models",
                         "With one of these the assistant understands you without the internet.", width=self._OW)
        self._manager, self._loaded = ModelManager(), loaded
        self._active_threads: dict[str, _ModelDownloadThread] = {}
        self._model_cards: dict[str, dict] = {}
        self.body.setSpacing(12)
        for model in self._manager.list_models():
            self.body.addWidget(self._model_card(model))
        self._storage_lbl = label("", "hint")
        self.footer.addWidget(self._storage_lbl, stretch=1)
        self.footer.addWidget(push("Open the folder", self._manager.open_models_folder))
        self._update_storage_summary()
        for thread in tuple(_MODEL_DOWNLOADS):  # still running since the last time this was open
            if thread.isRunning() and thread.model_key in self._model_cards:
                self._follow(thread)

    def _model_card(self, model):
        key = model["key"]
        name, use, package = _USES[key]
        frame, layout = card()
        head, below = QHBoxLayout(), QHBoxLayout()
        head.addWidget(label(name, "section"), stretch=1)
        state = QLabel()
        head.addWidget(state)
        layout.addLayout(head)
        words = QVBoxLayout()
        words.setSpacing(6)
        words.addWidget(label(use, "hint"))
        bar = QProgressBar()
        bar.setFixedHeight(6)
        bar.setTextVisible(False)
        bar.setAccessibleName(f"Download of {name}")
        bar.setStyleSheet(f"""
            QProgressBar {{ background: {C.PANEL2}; border: none; border-radius: 3px; }}
            QProgressBar::chunk {{ background: {C.PRI}; border-radius: 3px; }}
        """)
        words.addWidget(bar)
        progress = label("", "hint")
        words.addWidget(progress)
        words.addStretch()
        below.setSpacing(8)
        below.addLayout(words, stretch=1)
        use_it = push("Use this one", lambda: self._choose(key))
        use_it.setAccessibleName(f"Use this one: {name}")
        button = push("", lambda: self._press(key))
        for one in (use_it, button):
            below.addWidget(one, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(below)
        self._model_cards[key] = {"name": name, "size": model["size_mb"], "status_lbl": state, "pbar": bar,
                                  "p_lbl": progress, "use_btn": use_it, "action_btn": button}
        self._refresh_card(key)
        self._tell(key, "")
        if find_spec(package) is None:
            use_it.setEnabled(False)
            button.setEnabled(self._manager.is_installed(key))
            self._tell(key, "The installed app cannot run this one." if getattr(sys, "frozen", False)
                       else f"Needs the package {package.replace('_', '-')} first.")
        return frame

    def _tell(self, key, words):
        line = self._model_cards[key]["p_lbl"]
        line.setText(words)
        line.setVisible(bool(words))

    def _refresh_card(self, key):
        parts = self._model_cards[key]
        loading, installed = key in self._active_threads, self._manager.is_installed(key)
        used = installed and get_offline_stt_model() == key
        words, colour, action, kind = (
            ("Downloading", C.TEXT_MED, "Cancel", "plain") if loading else
            ("In use", C.GREEN, "Delete", "danger") if used else
            ("Downloaded", C.TEXT_MED, "Delete", "danger") if installed else
            (f"{parts['size']:.0f} MB", C.TEXT_DIM, "Download", "plain"))
        parts["status_lbl"].setText(words)
        parts["status_lbl"].setStyleSheet(f"color: {colour};")
        parts["pbar"].setVisible(loading)
        parts["use_btn"].setVisible(installed and not used)
        parts["action_btn"].setText(action)
        parts["action_btn"].setAccessibleName(f"{action}: {parts['name']}")
        set_kind(parts["action_btn"], kind)

    def _choose(self, key):
        save_offline_stt_model(key)
        for each in self._model_cards:
            self._refresh_card(each)
        self.chosen.emit()

    def _press(self, key):
        if key in self._active_threads:
            self._active_threads[key].cancel_token.cancel()
        elif self._manager.is_installed(key):
            self._manager.delete_model(key)
            self._tell(key, "")
            self._refresh_card(key)
            self._update_storage_summary()
        else:
            self._start_download(key)

    def _update_storage_summary(self):
        self._storage_lbl.setText(f"{self._manager.get_total_models_size_mb():.0f} MB used on this PC")

    def _start_download(self, key):
        from core.offline_fallback import CancellationToken
        from core.resource_governor import get_resource_governor
        global _MODEL_DOWNLOAD_CLEANUP_REGISTERED
        if key in self._active_threads:
            return
        if len(self._active_threads) >= get_resource_governor().get_effective_policy().max_expensive_operations:
            self._tell(key, "Finish or cancel the active download before starting another.")
            return
        if not _MODEL_DOWNLOAD_CLEANUP_REGISTERED:
            import atexit
            atexit.register(_finish_model_downloads)
            QApplication.instance().aboutToQuit.connect(_cancel_model_downloads)
            _MODEL_DOWNLOAD_CLEANUP_REGISTERED = True
        thread = _ModelDownloadThread(self._manager, key, CancellationToken())
        _MODEL_DOWNLOADS.add(thread)
        reference = weakref.ref(thread)

        def forget():
            worker = reference()
            if worker is not None:
                _MODEL_DOWNLOADS.discard(worker)
        thread.destroyed.connect(forget)
        # Preserve the existing result signal while using QThread's real,
        # zero-argument completion signal for native lifecycle cleanup.
        QThread.finished.__get__(thread, type(thread)).connect(thread.deleteLater)
        if self._loaded:
            thread.finished.connect(self._loaded)
        self._follow(thread)
        thread.start()

    def _follow(self, thread):
        """Show how a download goes."""
        thread.progress.connect(self._on_download_progress)
        thread.finished.connect(self._on_download_finished)
        self._active_threads[thread.model_key] = thread
        self._tell(thread.model_key, "Starting")
        self._refresh_card(thread.model_key)

    def _on_download_progress(self, key, done, total, percent):
        self._model_cards[key]["pbar"].setValue(percent)
        self._tell(key, f"{done / 1048576:.0f} of {total / 1048576:.0f} MB")

    def _on_download_finished(self, key, ok, message):
        self._active_threads.pop(key, None)
        self._refresh_card(key)
        self._tell(key, "" if ok else message)
        self._update_storage_summary()
