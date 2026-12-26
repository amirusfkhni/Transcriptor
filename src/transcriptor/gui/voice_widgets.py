"""Remembered voices on screen: the bar above a transcript that asks "Is this Ana?" or offers to remember
a voice, and the list of remembered people in Settings."""

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QInputDialog, QMessageBox, QVBoxLayout, QWidget

from .. import core, voices
from ..i18n import tr
from .widgets import ElidedLabel, IconButton, label


class _Learner(QObject):
    """Listens to one person in a recording and remembers their voice, on a background thread."""
    done = Signal(str)                        # a message for people

    def __init__(self, media, spans, name, new, parent=None):
        super().__init__(parent)
        self._work = media, spans, name, new

    def start(self):
        threading.Thread(target=self._run, name="voice", daemon=True).start()

    def _run(self):
        media, spans, name, new = self._work
        try:
            person = voices.learn(media, spans, name, new)
        except Exception as exc:                 # said on screen, never logged: it can hold a name
            self.done.emit(str(exc) or type(exc).__name__)
            return
        n = len(person.prints)
        self.done.emit(tr("{name}'s voiceprint now uses {n} recordings.").format(name=person.name, n=n) if n > 1 else
                       tr("{name}'s voice is remembered. You can forget it in Settings › Accuracy.").format(name=person.name))


class VoiceBar(QFrame):
    """One question at a time: is a suggested name right, then whether to remember a voice just named."""
    play = Signal(float)
    changed = Signal()                        # a name was confirmed or taken away
    toast = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ReviewBanner")
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(8)
        self.hear = IconButton("", "play", variant="ghost", color="accent", size=15, tooltip=tr("Hear this speaker"))
        self.hear.clicked.connect(self._hear)
        self.text = label("", "muted", wrap=True)
        self.text.setTextFormat(Qt.PlainText)
        self.yes = IconButton(tr("Yes"), "check", variant="primary", color="on_accent", size=15)
        self.yes.clicked.connect(self._yes)
        self.no = IconButton(tr("No"))
        self.no.clicked.connect(self._no)
        for w, stretch in ((self.hear, 0), (self.text, 1), (self.no, 0), (self.yes, 0)):
            row.addWidget(w, stretch)
        self.media = self.model = self.cfg = None
        self._offers: list = []               # speaker numbers whose voice could be remembered
        self._asking: tuple = ("", 0)         # "guess" or "offer", and the speaker it is about
        self._learners: list = []
        self.hide()

    def open(self, model, media, cfg):
        self.model, self.media, self.cfg, self._offers = model, media, cfg, []
        self.refresh()

    def close_transcript(self):
        self.model, self._offers = None, []
        self.hide()

    @property
    def on(self) -> bool:
        return bool(self.cfg and self.cfg.remember_voices)

    def _names(self) -> dict:
        return core.speaker_names(self.model.meta, marked=False)

    def _first(self, who) -> float:
        return next((r["start"] for r in self.model.rows if r["who"] == who), -1.0)

    # -- what to ask ------------------------------------------------------------ #
    def refresh(self):
        """After any change to the transcript: the first question that is still open."""
        self._asking = ("", 0)
        if self.model is not None:
            ids, names = self.model.speaker_ids(), self._names()
            guesses = core.speaker_guesses(self.model.meta)
            guess = next((w for w in ids if str(w) in guesses and str(w) in names), None)
            self._offers = [w for w in self._offers if w in ids and str(w) in names]
            if guess is not None:
                self._ask("guess", guess, names[str(guess)])
            elif self._offers and self.on:
                self._ask("offer", self._offers[0], names[str(self._offers[0])])
        self.setVisible(bool(self._asking[0]))

    def _ask(self, kind, who, name):
        self._asking = (kind, who)
        self.hear.setEnabled(self._first(who) >= 0)
        self.hear.setToolTip(tr("Hear Speaker {who}").format(who=who))
        known = voices.find(name) if self.on else None
        if kind == "guess":
            text, yes, no = tr("Speaker {who} sounds like {name}. Is that right?"), tr("Yes"), tr("No")
        elif known and known.prints:
            text, yes, no = tr("Use this recording too, to recognise {name} more surely?"), tr("Add"), tr("Not now")
        else:
            text, yes, no = tr("Remember {name}'s voice, to suggest the name in later recordings? A voiceprint is "
                               "personal data, so ask {name} first. It stays on this computer."), tr("Remember"), tr("Not now")
        self.text.setText(text.format(who=who, name=name))
        self.yes.setText(yes)
        self.yes.setToolTip(tr("Keep the name, and improve the voiceprint with this recording")
                            if kind == "guess" and known else "")
        self.no.setText(no)
        self.no.setToolTip(tr("Go back to “Speaker {who}”").format(who=who) if kind == "guess" else "")

    def named(self, before: dict, guesses: list):
        """Names were given in “Name the speakers”: *before* and *guesses* are how it was."""
        if self.model is None or not self.on:
            return
        for who in self.model.speaker_ids():
            name, was = self._names().get(str(who)), before.get(str(who))
            if not name or name in ("You", "Others", tr("You"), tr("Others")):
                continue
            known = voices.find(name)
            if str(who) in guesses and was == name:
                self._learn(who, name)                       # a suggestion that was right
            elif (was != name or not (known and known.prints)) and who not in self._offers:
                self._offers.append(who)
        self.refresh()

    # -- the answers ------------------------------------------------------------ #
    def _hear(self):
        if self.model is not None and self._first(self._asking[1]) >= 0:
            self.play.emit(self._first(self._asking[1]))

    def _yes(self):
        kind, who = self._asking
        if self.model is None or not kind:
            return
        name = self._names()[str(who)]
        if kind == "guess":
            self.model.rename_speaker(who, name)
            if self.on:
                self._learn(who, name)
            self.changed.emit()
        else:
            self._offers.remove(who)
            self._learn(who, name, asked=True)
            self.refresh()

    def _no(self):
        kind, who = self._asking
        if self.model is None or not kind:
            return
        if kind == "guess":
            self.model.rename_speaker(who, "")
            self.changed.emit()
        else:
            self._offers.remove(who)
            self.refresh()

    def _learn(self, who, name, asked=False):
        """*asked*: the user said to remember this voice, so tell how it went. A suggestion that was
        confirmed only improves a voiceprint that is already there."""
        spans = [(r["start"], r["end"]) for r in self.model.rows if r["who"] == who and r["start"] >= 0]
        job = _Learner(self.media, spans, name, asked, self)
        self._learners.append(job)

        def done(message):
            self._learners.remove(job)
            job.deleteLater()
            if asked:
                self.toast.emit(message)
        job.done.connect(done)
        if asked:
            self.toast.emit(tr("Listening to {name}'s voice…").format(name=name))
        job.start()


class PeopleList(QWidget):
    """The remembered people: rename or forget each, or forget everyone."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(2)
        self.people: list = []
        self.refresh()

    def refresh(self) -> None:
        found = voices.people()
        if self._col.count() and found == self.people:
            return
        self.people = found
        while item := self._col.takeAt(0):
            item.widget().hide()
            item.widget().deleteLater()
        if not found:
            self._col.addWidget(label(tr("Nobody yet. Name a speaker in a transcript (Edit → Name the speakers), then "
                                         "choose Remember."), "caption", wrap=True))
        for p in found:
            self._col.addWidget(self._row(p))
        if len(found) > 1:
            everyone = IconButton(tr("Forget everyone"), variant="link", color="accent")
            everyone.clicked.connect(self.forget_everyone)
            self._col.addWidget(everyone, 0, Qt.AlignRight)

    def _row(self, p) -> QWidget:
        line = QWidget()
        row = QHBoxLayout(line)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        name = ElidedLabel(p.name)
        name.setTextFormat(Qt.PlainText)
        row.addWidget(name, 1)
        n = len(p.prints)
        row.addWidget(label(tr("{n} recordings").format(n=n) if n > 1 else tr("1 recording") if n else
                            tr("The voice model changed: remember this voice again"), "caption"))
        for icon, tip, act in (("edit", tr("Rename {name}"), self.rename), ("trash", tr("Forget {name}"), self.forget)):
            b = IconButton("", icon, variant="ghost", color="text2", size=15, tooltip=tip.format(name=p.name))
            b.clicked.connect(lambda _=False, a=act: a(p))
            row.addWidget(b)
        return line

    def _do(self, work, *args):
        try:
            return work(*args)
        except OSError as exc:
            QMessageBox.warning(self, tr("Remembered voices"), tr("That couldn't be saved: {exc}").format(exc=exc))
        finally:
            self.refresh()
            self.changed.emit()

    def rename(self, p):
        name, ok = QInputDialog.getText(self, tr("Rename {name}").format(name=p.name), tr("Name"), text=p.name)
        if ok and name.strip() and name.strip() != p.name and self._do(voices.rename, p.id, name) is False:
            QMessageBox.information(self, tr("Remembered voices"),
                                    tr("Somebody called {name} is remembered already.").format(name=name.strip()))

    def _sure(self, question: str) -> bool:
        return QMessageBox.question(self, tr("Remembered voices"), question) == QMessageBox.Yes

    def forget(self, p):
        if self._sure(tr("Forget {name}'s voice? The voiceprint is deleted. Names in your transcripts stay.").format(name=p.name)):
            self._do(voices.forget, p.id)

    def forget_everyone(self):
        if self._sure(tr("Forget all {n} voices? The voiceprints are deleted. Names in your transcripts stay.").format(
                n=len(self.people))):
            self._do(voices.forget_all)

    def ask_when_off(self):
        """The feature was turned off: should what it knows go too?"""
        self.refresh()
        if not self.people:
            return
        box = QMessageBox(QMessageBox.Question, tr("Remembered voices"),
                          tr("Also delete the voiceprints of the people remembered ({n})?").format(n=len(self.people)),
                          parent=self)
        delete = box.addButton(tr("Delete them"), QMessageBox.DestructiveRole)
        keep = box.addButton(tr("Keep them"), QMessageBox.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.exec()
        if box.clickedButton() is delete:
            self._do(voices.forget_all)
