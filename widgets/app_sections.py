"""The places of the sidebar that show the workspace's pages, and the settings screen.

The pages themselves are the ones from `widgets.workspace`, so what they do is unchanged; only
where they appear is new. A page is built the first time its place is opened.
"""
from __future__ import annotations

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtWidgets import QHBoxLayout, QListWidget, QStackedWidget, QTabWidget, QVBoxLayout, QWidget

from core import i18n, languages
from theme import C, set_theme
from widgets.app_common import Screen, actions, screen_sheet, titled
from widgets.app_voice import NOTES, language_picker
from widgets.shell import GROUPS
from widgets.ui_kit import Dropdown, field, label, push


class PageHost:
    """What a workspace page expects from the window that holds it."""

    def __init__(self, window):
        self.open_memory = window._open_memory_panel
        self.open_provider = window._open_provider
        self.open_screen = window._agent_controls.settings
        self.open_audio = window._open_audio_devices
        self._window = window

    def open_guide(self) -> None:
        from widgets.setup_guide import SetupGuide
        SetupGuide(self._window, open_provider=self.open_provider, open_screen=self.open_screen,
                   open_audio=self.open_audio).show()


def page_class(name: str):
    from widgets import workspace
    return next(page for page in workspace.PAGES if page.name == name)


def build_page(window, name: str):
    from widgets.workspace import _extra_sheet
    page = page_class(name)(PageHost(window))
    page.setStyleSheet(screen_sheet() + _extra_sheet())
    return page


class Section(QWidget):
    """One sidebar place: its pages as tabs, built when first shown."""

    def __init__(self, window, names):
        super().__init__()
        self.setObjectName("screen")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(screen_sheet())
        self.window_, self.names = window, names
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.pages: dict = {}
        for name in names:
            holder = QWidget()
            QVBoxLayout(holder).setContentsMargins(0, 0, 0, 0)
            self.tabs.addTab(holder, name)
        self.tabs.tabBar().setVisible(len(names) > 1)
        if "Today" in names:  # the planner is the task manager's own window
            self.tabs.setCornerWidget(push("Open planner", window._open_planner))
        self.tabs.currentChanged.connect(lambda _index: self.refresh())
        layout.addWidget(self.tabs)

    def page(self, index: int):
        name = self.names[index]
        if name not in self.pages:
            self.pages[name] = build_page(self.window_, name)
            self.tabs.widget(index).layout().addWidget(self.pages[name])
        return self.pages[name]

    def refresh(self) -> None:
        self.page(self.tabs.currentIndex()).refresh()


def section(window, key: str) -> Section:
    return Section(window, GROUPS[key])


# ── Settings ─────────────────────────────────────────────────────────────────

CATEGORIES = ("General", "Appearance", "Language", "Voice", "AI Providers", "Memory", "Privacy", "Integrations",
              "Automation", "Notifications", "Advanced")


def theme_mode() -> str:
    return str(QSettings("AssistantWorker", "DesktopAgent").value("theme", "Dark"))


def save_theme(mode: str) -> None:
    QSettings("AssistantWorker", "DesktopAgent").setValue("theme", mode)
    set_theme(mode)


class SettingsScreen(QWidget):
    def __init__(self, window):
        super().__init__()
        self.setObjectName("screen")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(screen_sheet() + f"""
            QListWidget#categories {{ background: {C.PANEL}; border-right: 1px solid {C.BORDER}; padding: 10px 6px; outline: 0; }}
            QListWidget#categories::item {{ padding: 9px 10px; border-radius: 8px; color: {C.TEXT_DIM}; }}
            QListWidget#categories::item:selected {{ background: {C.PRI_GHO}; color: {C.WHITE}; }}""")
        self.window_ = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.list = QListWidget()
        self.list.setObjectName("categories")
        self.list.setAccessibleName("Settings categories")
        self.list.setFixedWidth(180)
        self.stack = QStackedWidget()
        self.built: dict = {}
        for name in CATEGORIES:
            self.list.addItem(name)
            holder = QWidget()
            QVBoxLayout(holder).setContentsMargins(0, 0, 0, 0)
            self.stack.addWidget(holder)
        self.list.currentRowChanged.connect(self.show_category)
        layout.addWidget(self.list)
        layout.addWidget(self.stack, 1)
        self.list.setCurrentRow(0)

    def show_category(self, index: int) -> None:
        name = CATEGORIES[index]
        holder = self.stack.widget(index)
        if name not in self.built:
            build = getattr(self, "_" + name.lower().replace(" ", "_"))
            self.built[name] = build()
            holder.layout().addWidget(self.built[name])
        self.stack.setCurrentIndex(index)
        self.built[name].refresh()

    def open_category(self, name: str) -> None:
        self.list.setCurrentRow(CATEGORIES.index(name))

    def refresh(self) -> None:
        self.show_category(self.list.currentRow())

    # Each returns a widget with `refresh`.

    def _cards(self, *cards) -> Screen:
        screen = Screen()
        for title, hint, build in cards:
            frame, box = titled(title, hint)
            build(box)
            screen.box.addWidget(frame)
        screen.box.addStretch()
        return screen

    def _general(self):
        return build_page(self.window_, "Settings")

    def _appearance(self):
        def build(box):
            mode = Dropdown()
            for value in ("Dark", "Light", "System"):
                mode.addItem(value, value)
            mode.setCurrentIndex(max(0, mode.findData(theme_mode())))
            mode.activated.connect(lambda index: save_theme(mode.itemData(index)))
            field(box, "Theme", mode)
            box.addLayout(actions(("Colour, name and voice", self.window_._open_customize),
                                  ("Fold or unfold the sidebar", self.window_._sidebar.toggle)))
        return self._cards(("Appearance", "", build))

    def _language(self):
        window = self.window_

        def build(box):
            app = Dropdown()
            for code, name in i18n.LANGUAGES.items():
                app.addItem(name, code)
            app.setProperty("i18n_verbatim", True)
            app.setCurrentIndex(app.findData(i18n.language()))
            app.activated.connect(lambda index: i18n.set_language(app.itemData(index)))
            self._app_language = app
            i18n.subscribe(self._show_language)
            field(box, "Application language", app)
            language_picker(box, "AI response language", languages.REPLY, window._language_changed)
            language_picker(box, "Voice input language", languages.LISTEN, window._language_changed)
            language_picker(box, "Voice output language", languages.SPEAK, window._language_changed)
            for words in NOTES:
                note = label(words, "hint")
                note.setWordWrap(True)
                box.addWidget(note)
        return self._cards(("Language", "", build))

    def _show_language(self, code: str) -> None:
        self._app_language.setCurrentIndex(self._app_language.findData(code))

    def _voice(self):
        def build(box):
            box.addLayout(actions(("Voice options", self.window_._toggle_voice_panel),
                                  ("Audio devices", self.window_._open_audio_devices),
                                  ("Offline models", self.window_._open_offline_models)))
        return self._cards(("Voice", "Who speaks, how fast, and which microphone is used.", build))

    def _ai_providers(self):
        def build(box):
            box.addWidget(push("Choose AI provider", self.window_._open_provider, "primary"))
        return self._cards(("AI provider", "Which service answers, its model and key.", build))

    def _memory(self):
        return build_page(self.window_, "Memory")

    def _privacy(self):
        section_ = Section(self.window_, ("Privacy", "Permissions"))
        return section_

    def _integrations(self):
        return build_page(self.window_, "Services")

    def _automation(self):
        return build_page(self.window_, "Workflows")

    def _notifications(self):
        page = build_page(self.window_, "Settings")
        page.only("Notifications")
        return page

    def _advanced(self):
        return Section(self.window_, ("About", "Health"))
