"""The first-run welcome: the usual language and how fast or accurate to be. Skippable."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QVBoxLayout

from .. import core
from ..config import AppConfig
from ..i18n import tr
from . import winfx
from .settings_panel import LANGUAGES, TOP_LANGUAGES, human_mb
from .theme import theme
from .widgets import ComboBox, IconButton, label

CHOICES = [("fast", tr("Quick results on any computer")),
           ("balanced", tr("Accurate and fast, right for most recordings")),
           ("best", tr("The most accurate, for difficult audio, but much slower")),
           ("telegram", tr("The quickest by far, for recordings in one language"))]


class ChoiceCard(QFrame):
    """One selectable option: a title, a line about it and the download it needs."""

    clicked = Signal(str)

    def __init__(self, key: str, text: str, recommended=False):
        super().__init__()
        self.key = key
        self.setObjectName("ChoiceCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(tr(core.PRESET_LABELS[key]))
        self.setAccessibleDescription(text)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label(tr(core.PRESET_LABELS[key]), "heading"))
        if recommended:
            top.addWidget(label(tr("Recommended"), "badge"))
        top.addStretch()
        lay.addLayout(top)
        lay.addWidget(label(text, "muted", wrap=True))
        model = core.PRESETS[key][0]
        lay.addWidget(label(tr("{model_label} model  ·  {human_mb} download, once").format(model_label=core.model_label(model), human_mb=human_mb(core.model_size_mb(model))), "caption"))

    def set_selected(self, on: bool):
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):
        self.clicked.emit(self.key)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space:
            self.clicked.emit(self.key)
        elif e.key() in (Qt.Key_Down, Qt.Key_Right):
            self.focusNextChild()
        elif e.key() in (Qt.Key_Up, Qt.Key_Left):
            self.focusPreviousChild()
        else:
            super().keyPressEvent(e)


class WelcomeDialog(QDialog):
    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle(tr("Welcome"))
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(8)
        root.addWidget(label(tr("Welcome to Transcriptor"), "title"))
        root.addWidget(label(tr("Two quick choices and you're ready. You can change both later in Settings."),
                             "muted", wrap=True))

        root.addSpacing(10)
        root.addWidget(label(tr("What language are your recordings usually in?"), "label"))
        self.language = ComboBox()
        self.language.setMaxVisibleItems(14)
        for name, code in LANGUAGES:
            self.language.addItem(name if code else tr("It varies (detect it each time)"), code)
        self.language.insertSeparator(TOP_LANGUAGES)
        self.language.setCurrentIndex(max(0, self.language.findData(cfg.language)))
        root.addWidget(self.language)

        root.addSpacing(10)
        root.addWidget(label(tr("How should it balance speed and accuracy?"), "label"))
        self.cards = {}
        for key, text in CHOICES:
            card = ChoiceCard(key, text, recommended=key == "balanced")
            card.clicked.connect(self.choose)
            root.addWidget(card)
            self.cards[key] = card
        self.choose(cfg.preset if cfg.preset in self.cards else "balanced")

        root.addSpacing(6)
        root.addWidget(label(tr("Everything runs on this computer. Your recordings are never uploaded."),
                             "caption", wrap=True))
        root.addSpacing(8)
        foot = QHBoxLayout()
        skip = IconButton(tr("Skip"), variant="link")
        skip.clicked.connect(self.reject)
        foot.addWidget(skip)
        foot.addStretch()
        go = IconButton(tr("Get started"), variant="primary", color="on_accent")
        go.setDefault(True)
        go.clicked.connect(self.accept)
        foot.addWidget(go)
        root.addLayout(foot)
        theme.changed.connect(self._style_titlebar)

    def choose(self, key: str):
        self.preset = key
        for k, card in self.cards.items():
            card.set_selected(k == key)

    def accept(self):
        self.cfg.language = self.language.currentData()
        self.cfg.preset = self.preset
        self.cfg.apply_preset()
        super().accept()

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._style_titlebar()
