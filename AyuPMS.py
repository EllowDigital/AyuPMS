"""AyuPMS • offline personal and family organizer for Windows."""
import base64
import csv
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
import zipfile
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QDate, QEvent, QFile, QIODevice, QLockFile, QMarginsF, QPropertyAnimation, QRectF, QSize, QSizeF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QImageReader, QKeySequence, QPageLayout, QPageSize, QPainter, QPalette, QPen, QPixmap, QShortcut, QTextCharFormat, QTextDocument
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (
    QApplication, QCalendarWidget, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)


NAME = "AyuPMS"
SUBTITLE = "PERSONAL & FAMILY MANAGEMENT SYSTEM"
TAGLINE = "Smarter Living. Better Patient Care."
ROOT = Path(r"C:\Users\Public\EllowDigital\AyuPMS")
GROUPS = ("medical", "prescriptions", "reports", "personal")
LOGO = """<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">
<rect width="96" height="96" rx="24" fill="#147457"/><path d="M23 47 48 25l25 22v25H56V55H40v17H23Z" fill="#fff"/>
<path d="M50 29q1-17 20-17-1 16-20 17" fill="#a9e4ad"/></svg>"""
ICONS = {
    "Dashboard": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "My Family": '<circle cx="9" cy="8" r="3"/><path d="M2 20v-2a7 7 0 0114 0v2M15 5a3 3 0 010 6m3 3q4 1 4 6"/>',
    "Health Center": '<path d="M20 5q-4-4-8 1Q8 1 4 5q-5 5 8 15Q25 10 20 5Z"/><path d="M5 12h4l2-3 2 6 2-3h4"/>',
    "My Records": '<path d="M3 6h7l2 3h9v11H3Z"/>',
    "Settings": '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
}


def svg_pixmap(svg):
    pix = QPixmap()
    pix.loadFromData(svg.encode(), "SVG")
    return pix


def icon_svg(name):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#268662" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>'


class Storage:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.assets = self.root / "assets"
        self.db = self.root / "db"
        self.file = self.db / "ayupms.db"
        self.documents = self.db / "documents"
        self.backups = self.db / "backups"
        self.exports = self.db / "exports"
        for folder in [self.assets / "icons", self.backups, self.exports, self.db / "logs",
                       *(self.documents / key for key in GROUPS)]:
            folder.mkdir(parents=True, exist_ok=True)
        bundled = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        self.logo = self.assets / "logo.png"
        default = bundled / "assets" / "logo.png"
        if not self.logo.exists():
            if default.is_file():
                shutil.copyfile(default, self.logo)
            elif not svg_pixmap(LOGO).save(str(self.logo), "PNG"):
                raise OSError("Could not create the application logo.")
        for name in ICONS:
            filename = name.lower().replace(" ", "-") + ".svg"
            custom = self.assets / "icons" / filename
            if not custom.exists():
                original = bundled / "assets" / "icons" / filename
                if original.is_file():
                    shutil.copyfile(original, custom)
                else:
                    custom.write_text(icon_svg(name), encoding="utf-8")

    def logo_pixmap(self):
        pix = QPixmap(str(self.logo))
        return svg_pixmap(LOGO) if pix.isNull() else pix

    def attachment(self, relative):
        if not re.fullmatch(r"(medical|personal|prescriptions|reports)/[a-f0-9]{64}\.(pdf|jpg|png|webp|bmp|gif|tif)", relative):
            raise ValueError("Invalid stored attachment path.")
        path = (self.documents / relative).resolve()
        if not path.is_relative_to(self.documents.resolve()):
            raise ValueError("Attachment is outside the household folder.")
        return path

    def import_file(self, source, group, photo=False):
        if group not in GROUPS:
            raise ValueError("Unknown document category.")
        source = Path(source)
        if not source.is_file():
            raise ValueError("Choose an existing file.")
        with tempfile.NamedTemporaryFile(dir=self.documents / group, delete=False, suffix=".part") as tmp:
            stage = Path(tmp.name)
        try:
            digest = hashlib.sha256()
            with source.open("rb") as infile, stage.open("wb") as out:
                for chunk in iter(lambda: infile.read(1024 * 1024), b""):
                    out.write(chunk)
                    digest.update(chunk)
            with stage.open("rb") as handle:
                pdf = handle.read(5) == b"%PDF-"
            if pdf and not photo:
                doc = QPdfDocument()
                result = doc.load(str(stage))
                doc.close()
                del doc
                if result not in (QPdfDocument.Error.None_, QPdfDocument.Error.IncorrectPassword):
                    raise ValueError("This PDF could not be read.")
                extension = "pdf"
            else:
                reader = QImageReader(str(stage))
                reader.setDecideFormatFromContent(True)
                extension = bytes(reader.format()).decode().lower()
                extension = {"jpeg": "jpg", "tiff": "tif"}.get(extension, extension)
                readable = reader.canRead()
                del reader
                if extension not in ("jpg", "png", "webp", "bmp", "gif", "tif") or not readable:
                    raise ValueError("Choose a supported image" + ("." if photo else " or PDF."))
            relative = f"{group}/{digest.hexdigest()}.{extension}"
            destination = self.attachment(relative)
            if destination.exists():
                if file_hash(destination) != digest.hexdigest():
                    raise ValueError("An existing attachment failed its integrity check.")
            else:
                stage.replace(destination)
            return relative
        finally:
            stage.unlink(missing_ok=True)

    def icon(self, name):
        path = self.assets / "icons" / (name.lower().replace(" ", "-") + ".svg")
        if path.is_file():
            return QIcon(str(path))
        return QIcon(svg_pixmap(icon_svg(name)))


def label(text, role=""):
    widget = QLabel(str(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(True)
    return widget


def button(text, callback, primary=False):
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        widget.setObjectName("primary")
    widget.clicked.connect(lambda checked=False: callback())
    return widget


def panel():
    widget = QFrame()
    widget.setObjectName("panel")
    return widget


def theme(app, compact=False):
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    # Scroll contents, generated form labels, popups and native-backed views
    # must share the same surface/text pairs, including in Windows dark mode.
    palette = QPalette()
    for role, color in (
        ("Window", "#f4f7f5"), ("WindowText", "#183a2d"), ("Base", "#ffffff"),
        ("AlternateBase", "#f3f8f5"), ("Text", "#183a2d"), ("Button", "#ffffff"),
        ("ButtonText", "#183a2d"), ("PlaceholderText", "#587063"), ("Highlight", "#186348"),
        ("HighlightedText", "#ffffff"), ("Accent", "#146547"), ("Link", "#126347"),
        ("LinkVisited", "#405788"), ("ToolTipBase", "#193d30"), ("ToolTipText", "#ffffff"),
        ("Light", "#ffffff"), ("Midlight", "#ebf2ed"), ("Mid", "#b7c9bd"),
        ("Dark", "#60786b"), ("Shadow", "#32473b"), ("BrightText", "#ffffff"),
    ):
        palette.setColor(QPalette.ColorRole[role], QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#63746a"))
    app.setPalette(palette)
    app.setFont(QFont("Segoe UI", 9 if compact else 10))
    app.setStyleSheet("""
    QWidget { color: #19372e; } QMainWindow, QDialog, QWidget#page { background: #f4f7f5; }
    QLabel { background: transparent; } QLabel#heading {font-size: 27px; font-weight: 700;}
    QLabel#brand {font-size: 26px; font-weight: 700; color:#155c45;}
    QLabel#sub {font-size: 11px; font-weight: 700; color:#377356;}
    QLabel#muted {color:#506b5f;} QLabel#section {font-size: 17px; font-weight: 600;}
    QLabel#stat {font-size: 27px; font-weight: 700; color:#17674e;}
    QFrame#panel, QFrame#sidebar {background: white; border:1px solid #d7e4dc; border-radius:10px;}
    QFrame#sidebar {border:0;border-right:1px solid #d7e4dc;border-radius:0;}
    QFrame#topbar {background:white;border:0;border-bottom:1px solid #d7e4dc;}
    QLabel#fieldLabel {color:#294c39;font-weight:600;}
    QLabel#formError {background:#fff1ed;color:#8b3025;border:1px solid #e6beb6;border-radius:6px;padding:7px;}
    QPushButton {background:white; border:1px solid #bdd2c6;
    border-radius:6px; padding:7px 12px;} QPushButton:hover {background:#e9f4ec;}
    QPushButton:disabled {color:#84968b; background:#f2f4f2;}
    QPushButton#primary {background:#146d50;color:white;border:1px solid #146d50;font-weight:600;}
    QPushButton#primary:hover {background:#105b42;} QPushButton#primary:disabled {background:#e4ece6;color:#526559;border-color:#cfdad2;}
    QPushButton:focus,QPushButton#nav:focus,QPushButton#primary:focus {border:2px solid #428361;padding:6px 11px;}
    QPushButton#nav {text-align:left;border:0;padding:10px;} QPushButton#nav:checked {background:#e2f3e8;color:#11553d;font-weight:bold;}
    QLineEdit,QTextEdit,QComboBox,QSpinBox {background:white;border:1px solid #b9cbc1;border-radius:5px;padding:5px;}
    QLineEdit:focus,QTextEdit:focus,QComboBox:focus,QSpinBox:focus {border:2px solid #187956;padding:4px;}
    QWidget[invalid="true"] {border:2px solid #a53f32;border-radius:5px;}
    QComboBox QAbstractItemView {background:white;color:#183a2d;selection-background-color:#186348;selection-color:white;}
    QTableWidget,QListWidget {background:white; alternate-background-color:#f4f8f5; border:1px solid #dae5de;
    border-radius:6px; gridline-color:#e5ede7;selection-background-color:#d3ecde;selection-color:#163c29;}
    QHeaderView::section {background:#edf4ef;border:0;border-bottom:1px solid #cfdfd4;padding:7px;color:#355e47;font-weight:bold;}
    QWidget#formBody {background:#f4f7f5;} QScrollArea {border:0;background:transparent;}
    QToolTip {background:#193d30;color:white;padding:4px;border:0;}
    """)


def fit_window(widget, width, height):
    parent = widget.parentWidget()
    screen = parent.screen() if parent else widget.screen()
    area = screen.availableGeometry()
    width, height = min(width, area.width()-24), min(height, area.height()-52)
    if parent and parent.window().isVisible():
        width = min(width, parent.window().width())
        height = min(height, parent.window().height())
    widget.resize(width, height)


class AdaptiveGrid(QWidget):
    """Rearrange existing widgets as space changes, preserving focus and input."""
    def __init__(self, breakpoints):
        super().__init__()
        self.breakpoints = breakpoints
        self.cells = []
        self.columns = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def add(self, widget, full=False):
        self.cells.append((widget, full))
        self.reflow(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def reflow(self, force=False):
        columns = max(n for width, n in self.breakpoints if self.width() >= width)
        if columns == self.columns and not force:
            return
        for widget, _ in self.cells:
            self.grid.removeWidget(widget)
        for index in range(max(self.columns, columns)):
            self.grid.setColumnStretch(index, int(index < columns))
        self.columns = columns
        row = col = 0
        for widget, full in self.cells:
            if widget.isHidden() and widget.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
                continue
            if full and col:
                row, col = row + 1, 0
            span = columns if full else 1
            self.grid.addWidget(widget, row, col, 1, span)
            col += span
            if col == columns:
                row, col = row + 1, 0


class Shell(QMainWindow):
    def __init__(self, storage):
        super().__init__()
        self.storage = storage
        self.setWindowTitle(NAME)
        self.setWindowIcon(QIcon(storage.logo_pixmap()))
        self.setMinimumSize(360, 320)
        fit_window(self, 1180, 780)
        host = QWidget()
        self.setCentralWidget(host)
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.sidebar = sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(202)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 24, 14, 18)
        mark = QLabel()
        mark.setPixmap(storage.logo_pixmap().scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        side.addWidget(mark)
        side.addWidget(label(NAME, "brand"))
        side.addWidget(label(SUBTITLE, "sub"))
        side.addSpacing(20)
        self.nav = {}
        for name in ICONS:
            item = button(name, lambda n=name: self.navigate(n))
            item.setObjectName("nav")
            item.setIcon(storage.icon(name))
            item.setIconSize(QSize(20, 20))
            item.setCheckable(True)
            side.addWidget(item)
            self.nav[name] = item
        side.addStretch()
        self.side = side
        self.stack = QStackedWidget()
        self.opacity = QGraphicsOpacityEffect(self.stack)
        self.opacity.setOpacity(1)
        self.stack.setGraphicsEffect(self.opacity)
        self.fade = QPropertyAnimation(self.opacity, b"opacity", self)
        self.fade.setDuration(130)
        self.fade.setStartValue(0.86)
        self.fade.setEndValue(1.0)
        layout.addWidget(sidebar)
        content = QVBoxLayout()
        content.setSpacing(0)
        layout.addLayout(content, 1)
        self.topbar = QFrame()
        self.topbar.setObjectName("topbar")
        self.top_actions = QHBoxLayout(self.topbar)
        self.top_actions.setContentsMargins(12, 6, 12, 6)
        self.top_actions.addWidget(label(NAME, "section"))
        self.section_picker = QComboBox()
        self.section_picker.setAccessibleName("Navigate to section")
        for name in ICONS:
            self.section_picker.addItem(storage.icon(name), name)
        self.section_picker.activated.connect(lambda _: self.navigate(self.section_picker.currentText()))
        self.top_actions.addWidget(self.section_picker, 1)
        content.addWidget(self.topbar)
        content.addWidget(self.stack, 1)
        self.pages = {}
        self.adapt_navigation()

    def adapt_navigation(self):
        compact = self.width() < 920 or self.height() < 510
        self.sidebar.setVisible(not compact)
        self.topbar.setVisible(compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "topbar"):
            self.adapt_navigation()

    def navigate(self, name):
        self.section_picker.setCurrentText(name)
        for key, item in self.nav.items():
            item.setChecked(key == name)
        if name in self.pages:
            page = self.pages[name]
            changed = self.stack.currentWidget() is not page
            self.stack.setCurrentWidget(page)
            page.refresh()
            if changed and self.isVisible():
                self.fade.stop()
                self.fade.start()


class Security:
    ITERATIONS = 600_000
    SCHEMA = """CREATE TABLE security_settings (
        id INTEGER PRIMARY KEY CHECK(id=1), iterations INTEGER NOT NULL,
        salt BLOB NOT NULL, password_hash BLOB NOT NULL, recovery_salt BLOB NOT NULL,
        recovery_hash BLOB NOT NULL)"""

    def __init__(self, conn):
        self.conn = conn

    def configured(self):
        return self.conn.execute("SELECT 1 FROM security_settings WHERE id=1").fetchone() is not None

    @staticmethod
    def digest(value, salt, rounds):
        return hashlib.pbkdf2_hmac("sha256", value.encode("utf-8"), salt, rounds)

    @staticmethod
    def new_key():
        key = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
        return "-".join(key[i:i + 4] for i in range(0, len(key), 4))

    @staticmethod
    def check_password(value, confirmation):
        if len(value) < 10 or not value.strip():
            raise ValueError("Use at least 10 characters for the master password.")
        if value != confirmation:
            raise ValueError("The two passwords differ. Enter them again.")

    def verify(self, value, recovery=False):
        row = self.conn.execute("SELECT iterations,salt,password_hash,recovery_salt,recovery_hash FROM security_settings WHERE id=1").fetchone()
        if not row or not 100_000 <= row[0] <= 5_000_000:
            return False
        if recovery:
            value = value.strip().upper().replace("-", "").replace(" ", "")
        salt, expected = row[3:5] if recovery else row[1:3]
        return hmac.compare_digest(self.digest(value, salt, row[0]), expected)

    def setup(self, password, recovery_key):
        self.check_password(password, password)
        salt, recovery_salt = secrets.token_bytes(32), secrets.token_bytes(32)
        with self.conn:
            self.conn.execute("INSERT INTO security_settings VALUES (1,?,?,?,?,?)", (
                self.ITERATIONS, salt, self.digest(password, salt, self.ITERATIONS), recovery_salt,
                self.digest(recovery_key.replace("-", ""), recovery_salt, self.ITERATIONS)))

    def change(self, existing, password, recovery=False):
        self.check_password(password, password)
        if not self.verify(existing, recovery):
            raise ValueError("The supplied credential could not be verified.")
        salt = secrets.token_bytes(32)
        rounds = self.conn.execute("SELECT iterations FROM security_settings WHERE id=1").fetchone()[0]
        with self.conn:
            self.conn.execute("UPDATE security_settings SET salt=?,password_hash=? WHERE id=1",
                              (salt, self.digest(password, salt, rounds)))


class AuthDialog(QDialog):
    def __init__(self, security, storage, mode=None, parent=None):
        super().__init__(parent)
        self.security = security
        self.mode = mode or ("login" if security.configured() else "setup")
        self.setWindowTitle(NAME)
        self.setWindowIcon(QIcon(storage.logo_pixmap()))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 14)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName("formBody")
        self.box = QVBoxLayout(content)
        self.box.setContentsMargins(10, 10, 10, 8)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        self.box.setSpacing(10)
        mark = QLabel()
        mark.setPixmap(storage.logo_pixmap().scaled(54, 54, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.box.addWidget(mark)
        self.box.addWidget(label(NAME, "brand"))
        self.box.addWidget(label(SUBTITLE, "sub"))
        self.box.addWidget(label(TAGLINE, "muted"))
        self.heading = label("", "section")
        self.box.addWidget(self.heading)
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.box.addLayout(self.form)
        self.inputs = []
        for caption in ("Master password", "New password", "Confirm password"):
            edit = QLineEdit()
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.setMaxLength(512)
            self.form.addRow(caption, edit)
            self.inputs.append(edit)
        self.feedback = label("", "muted")
        self.box.addWidget(self.feedback)
        self.submit = button("", self.apply, True)
        self.submit.setDefault(True)
        outer.addWidget(self.submit)
        self.recovery = button("", self.toggle_recovery)
        self.recovery.setAutoDefault(False)
        outer.addWidget(self.recovery)
        self.render()

    def render(self):
        titles = {"setup": "Welcome • Set up your household", "login": "Unlock your household",
                  "change": "Change master password", "recover": "Recover access"}
        self.heading.setText(titles[self.mode])
        for index, widget in enumerate(self.inputs):
            widget.clear()
            self.form.setRowVisible(widget, (index == 0 and self.mode != "setup") or (index > 0 and self.mode != "login"))
        self.form.labelForField(self.inputs[0]).setText("Recovery key" if self.mode == "recover" else "Master password")
        self.feedback.setText("Use 10 or more characters. The app lock protects the interface. Local files and backups are unencrypted." if self.mode != "login" else "")
        self.submit.setText({"setup": "Create household", "login": "Unlock", "change": "Save password", "recover": "Reset password"}[self.mode])
        self.recovery.setVisible(self.mode in ("login", "recover"))
        self.recovery.setText("Use recovery key" if self.mode == "login" else "Back to login")
        self.inputs[1 if self.mode == "setup" else 0].setFocus()
        fit_window(self, 460, 415 if self.mode == "login" else 515)

    def toggle_recovery(self):
        self.mode = "recover" if self.mode == "login" else "login"
        self.render()

    def apply(self):
        current, password, confirmation = (w.text() for w in self.inputs)
        try:
            if self.mode == "login":
                if not self.security.verify(current):
                    raise ValueError("Incorrect master password.")
            else:
                self.security.check_password(password, confirmation)
                if self.mode == "setup":
                    key = self.security.new_key()
                    notice = QMessageBox(self)
                    notice.setWindowTitle("Save your recovery key")
                    notice.setText("Store this key somewhere private. It can reset your master password.")
                    notice.setInformativeText(key)
                    notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                    notice.setStandardButtons(QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel)
                    notice.setButtonText(QMessageBox.StandardButton.Save, "I saved my recovery key")
                    if notice.exec() != QMessageBox.StandardButton.Save:
                        return
                    self.security.setup(password, key)
                else:
                    self.security.change(current, password, self.mode == "recover")
            self.accept()
        except (ValueError, sqlite3.Error) as exc:
            self.feedback.setText(str(exc))


@dataclass(frozen=True)
class Field:
    key: str
    title: str
    kind: str = "text"
    required: bool = False
    options: tuple = ()
    default: str = ""


def choice(key, title, options, default=""):
    values = tuple(options.split("|"))
    return Field(key, title, "choice", True, values, default or values[0])


def title_field(title):
    return Field("title", title, required=True)


def day(key="day", title="Date", required=True):
    return Field(key, title, "date", required, default="today" if required else "")


NOTES = Field("notes", "Notes", "memo")
MEMBER = Field("member_id", "Family member", "member", True)
MEMBER_FIELDS = (
    Field("name", "Full name", required=True), Field("photo", "Profile photo", "photo"),
    Field("relationship", "Relationship"), Field("gender", "Gender"), day("dob", "Date of birth", False),
    Field("blood_group", "Blood group"), Field("phone", "Phone"), Field("email", "Email", "email"),
    Field("address", "Address", "memo"), Field("emergency", "Emergency contact"), NOTES,
)


@dataclass(frozen=True)
class Module:
    title: str
    fields: tuple
    columns: tuple
    order: str = "id DESC"


def record(title, fields, columns, order="day DESC, id DESC"):
    return Module(title, (MEMBER, *fields), tuple(columns.split()), order)


MODULES = {
    "family_members": Module("Family members", MEMBER_FIELDS, ("uid", "name", "relationship", "dob", "phone"), "name COLLATE NOCASE"),
    "health_conditions": record("Conditions", (title_field("Condition"), day("day", "Recorded on"), Field("doctor", "Doctor"), NOTES), "title day doctor"),
    "allergies": record("Allergies", (title_field("Allergen"), day("day", "Recorded on"), Field("reaction", "Recorded reaction"), NOTES), "title day reaction"),
    "medical_history": record("Medical history", (title_field("Entry"), choice("category", "Type", "Past illness|Surgery|Prescription|Other"), day(), Field("doctor", "Doctor"), NOTES), "title category day doctor"),
    "doctor_visits": record("Doctor visits", (title_field("Doctor"), Field("clinic", "Clinic or hospital"), day(), Field("purpose", "Purpose"), NOTES), "title clinic day purpose"),
    "medicines": record("Medicines", (title_field("Medicine name"), Field("dose", "Dosage"), Field("frequency", "Frequency"),
        day("start", "Start date"), day("end", "End date", False), Field("instructions", "Instructions", "memo"),
        Field("doctor", "Prescribing doctor"), choice("status", "Status", "Active|Completed|Paused"),
        Field("daily_time", "Daily reminder time", "time"), day("refill", "Refill reminder date", False)),
        "title dose frequency status refill", "start DESC, id DESC"),
    "vaccinations": record("Vaccinations", (title_field("Vaccine"), day(), Field("dose", "Dose"), day("next_due", "Next due date", False), NOTES), "title day dose next_due"),
    "prescriptions": record("Prescriptions", (Field("title", "Record title", required=True, default="Prescription record"),
        day("day", "Record date"), Field("doctor", "Prescriber, if recorded"), NOTES), "day title doctor"),
    "health_measurements": record("Measurements", (choice("title", "Measurement", "Blood pressure|Weight|Height|Temperature|Blood sugar|Other"),
        Field("detail", "Other measurement name"), day(), Field("value", "Value", "number", True),
        Field("diastolic", "Diastolic (blood pressure)", "number"), Field("unit", "Unit", required=True), NOTES), "title day value diastolic unit"),
    "appointments": record("Appointments", (title_field("Doctor"), Field("clinic", "Clinic or hospital"), day(),
        Field("time", "Appointment time", "time", True), Field("purpose", "Purpose"), choice("status", "Status", "Scheduled|Completed|Cancelled"),
        day("follow_up", "Follow-up date", False), NOTES), "day time title clinic status", "day DESC, time DESC"),
    "medical_notes": record("Medical notes", (title_field("Title"), choice("category", "Type", "Health note|Visit summary|Treatment note|Personal observation|Symptom"), day(), NOTES), "title day category"),
    "documents": record("Documents", (title_field("Document title"), choice("category", "Category", "Medical|Prescription|Report|Bill|Identity|Insurance|Other"),
        day("day", "Document date"), Field("tags", "Tags"), Field("file", "PDF or image", "document", True), NOTES), "title category day tags"),
    "emergency_contacts": record("Emergency contacts", (title_field("Contact name"), Field("relationship", "Relationship"),
        Field("phone", "Phone", required=True), Field("email", "Email", "email"), NOTES), "title relationship phone", "title COLLATE NOCASE"),
    "personal_notes": record("Personal information", (title_field("Title"), choice("category", "Category", "Personal note|Insurance|Document details|Family information|Other"),
        day(), day("expiry", "Expiry date", False), NOTES), "title category day expiry"),
    "important_dates": record("Important dates", (title_field("Event"), choice("category", "Type", "Birthday|Anniversary|Medical checkup|Other"),
        day(), choice("repeat", "Repeat", "Once|Yearly"), NOTES), "title category day repeat"),
    "expenses": record("Expenses", (title_field("Description"), choice("category", "Category", "Medicine|Doctor consultation|Laboratory|Other medical|Household|Personal"),
        day(), Field("amount", "Amount", "money", True), Field("payment", "Payment method"), NOTES), "title category day amount payment"),
}
HEALTH = ("medical_history", "health_conditions", "allergies", "doctor_visits", "medicines", "prescriptions", "vaccinations", "health_measurements", "appointments", "medical_notes")
MEDICINE_LINE = (("name", "Medicine"), ("strength", "Strength or form"), ("dose", "Dose"),
                 ("frequency", "Frequency"), ("duration", "Duration"), ("quantity", "Quantity"), ("directions", "Directions"))
RECORDS = ("documents", "personal_notes", "emergency_contacts", "important_dates", "expenses")


def column_title(table, key):
    return next((f.title for f in MODULES[table].fields if f.key == key), {"uid": "Member ID", "member_name": "Family member"}.get(key, key))


class FieldError(ValueError):
    def __init__(self, key, message):
        super().__init__(message)
        self.key = key


class Database:
    VERSION = 2

    def __init__(self, storage):
        self.storage = storage
        self.conn = sqlite3.connect(storage.file, timeout=10)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA trusted_schema=OFF")
            self.migrate()
        except Exception:
            self.conn.close()
            raise

    def migrate(self):
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > self.VERSION:
            raise ValueError("This household needs a newer version of AyuPMS.")
        if version == self.VERSION:
            self.check_schema(self.conn)
            return
        if version == 1:
            self.upgrade_v1(self.conn)
            return
        if self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
            raise ValueError("Unrecognized database. It has been preserved.")
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute(Security.SCHEMA)
            self.conn.execute("CREATE TABLE app_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self.conn.execute("CREATE TABLE audit_logs(id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, action TEXT NOT NULL, entity TEXT NOT NULL, record_id INTEGER)")
            for table, spec in MODULES.items():
                if table == "prescriptions":
                    continue
                columns = ["id INTEGER PRIMARY KEY AUTOINCREMENT", "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP"]
                if table == "family_members":
                    columns.extend(("uid TEXT NOT NULL UNIQUE", "archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1))"))
                for f in spec.fields:
                    if f.kind == "member":
                        columns.append("member_id INTEGER NOT NULL REFERENCES family_members(id) ON DELETE RESTRICT")
                    else:
                        check = f" CHECK(length(trim({f.key}))>0)" if f.required else ""
                        if f.kind == "choice":
                            check = f" CHECK({f.key} IN {f.options!r})"
                        columns.append(f"{f.key} TEXT NOT NULL{check}")
                self.conn.execute(f"CREATE TABLE {table} ({', '.join(columns)})")
                if table != "family_members":
                    index_columns = "member_id, day" if any(f.key == "day" for f in spec.fields) else "member_id"
                    self.conn.execute(f"CREATE INDEX idx_{table}_member ON {table}({index_columns})")
            self.conn.execute("CREATE INDEX idx_family_name ON family_members(name COLLATE NOCASE)")
            self.conn.execute("CREATE TABLE medicine_history(id INTEGER PRIMARY KEY, medicine_id INTEGER REFERENCES medicines(id) ON DELETE SET NULL, member_id INTEGER NOT NULL REFERENCES family_members(id), at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, action TEXT NOT NULL, snapshot TEXT NOT NULL)")
            self.conn.execute("CREATE TABLE reminders(event_key TEXT PRIMARY KEY, member_id INTEGER NOT NULL REFERENCES family_members(id), shown_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
            self.add_prescription_tables(self.conn)
            self.conn.execute(f"PRAGMA user_version={self.VERSION}")

    @staticmethod
    def add_prescription_tables(conn):
        conn.execute("""CREATE TABLE prescriptions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            member_id INTEGER NOT NULL REFERENCES family_members(id) ON DELETE RESTRICT,
            title TEXT NOT NULL CHECK(length(trim(title))>0), day TEXT NOT NULL,
            doctor TEXT NOT NULL, notes TEXT NOT NULL)""")
        conn.execute("CREATE INDEX idx_prescriptions_member ON prescriptions(member_id, day)")
        conn.execute("""CREATE TABLE prescription_items(
            prescription_id INTEGER NOT NULL REFERENCES prescriptions(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK(position>=0), name TEXT NOT NULL CHECK(length(trim(name))>0),
            strength TEXT NOT NULL, dose TEXT NOT NULL, frequency TEXT NOT NULL, duration TEXT NOT NULL,
            quantity TEXT NOT NULL, directions TEXT NOT NULL, PRIMARY KEY(prescription_id,position))""")

    @classmethod
    def upgrade_v1(cls, conn):
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            cls.check_schema(conn, 1)
            cls.add_prescription_tables(conn)
            conn.execute("PRAGMA user_version=2")
            cls.check_schema(conn)

    @classmethod
    def check_schema(cls, conn, version=None):
        version = cls.VERSION if version is None else version
        if conn.execute("PRAGMA user_version").fetchone()[0] != version:
            raise ValueError("The household database version is unsupported.")
        required = {**{t: {"id", "created_at", *(f.key for f in spec.fields)} for t, spec in MODULES.items()},
                    "security_settings": {"id","iterations","salt","password_hash","recovery_salt","recovery_hash"},
                    "audit_logs": {"id","at","action","entity","record_id"}, "app_settings": {"key","value"},
                    "medicine_history": {"id","medicine_id","member_id","at","action","snapshot"}, "reminders": {"event_key","member_id","shown_at"}}
        required["family_members"].update(("uid", "archived"))
        if version == 1:
            del required["prescriptions"]
        else:
            required["prescription_items"] = {"prescription_id","position",*(k for k,_ in MEDICINE_LINE)}
        for table, fields in required.items():
            if not fields.issubset({r[1] for r in conn.execute(f"PRAGMA table_info({table})")}):
                raise ValueError(f"The household database is missing required fields in {table}.")
        if not Security(conn).configured() and any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in MODULES if t in required):
            raise ValueError("Existing records lack a valid security configuration. Restore a verified backup.")

    def setting(self, key, default=""):
        row = self.conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def settings(self, changes):
        with self.conn:
            self.conn.executemany("INSERT INTO app_settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", changes.items())

    def audit(self, action, table, ident):
        self.conn.execute("INSERT INTO audit_logs(action,entity,record_id) VALUES (?,?,?)", (action, table, ident))

    def rows(self, table, member=None, search="", archived=False):
        spec = MODULES[table]
        if table == "family_members":
            result = self.conn.execute("SELECT * FROM family_members WHERE archived=? ORDER BY name COLLATE NOCASE,id", (int(archived),))
        else:
            extra = ""
            if table == "prescriptions" and search.strip():
                extra = ", (SELECT group_concat(i.name, ' ') FROM prescription_items i WHERE i.prescription_id=r.id) AS medicine_names"
            query = f"SELECT r.*,m.name AS member_name{extra} FROM {table} r JOIN family_members m ON m.id=r.member_id"
            order = ", ".join("r." + part.strip() for part in spec.order.split(","))
            if member is None:
                result = self.conn.execute(f"{query} WHERE m.archived=0 ORDER BY {order}")
            else:
                result = self.conn.execute(f"{query} WHERE r.member_id=? ORDER BY {order}", (member,))
        term = search.strip().casefold()
        return [dict(row) for row in result if not term or any(term in str(val).casefold() for val in row)]

    def get(self, table, ident):
        if table not in MODULES:
            raise ValueError("Unknown record type.")
        row = self.conn.execute(f"SELECT * FROM {table} WHERE id=?", (ident,)).fetchone()
        if not row:
            raise ValueError("Record no longer exists.")
        return dict(row)

    def prescription_lines(self, ident):
        return [dict(r) for r in self.conn.execute(
            "SELECT name,strength,dose,frequency,duration,quantity,directions FROM prescription_items WHERE prescription_id=? ORDER BY position", (ident,))]

    def save(self, table, values, ident=None, *, medicine_lines=None):
        spec = MODULES[table]
        data = {}
        for f in spec.fields:
            v = str(values.get(f.key, "") or "").strip()
            if f.required and not v:
                raise FieldError(f.key, f"Enter {f.title.lower()}.")
            if len(v) > (40000 if f.kind == "memo" else 500):
                raise FieldError(f.key, f"{f.title} is too long.")
            if v:
                try:
                    if f.kind == "date":
                        v = date.fromisoformat(v).isoformat()
                    elif f.kind == "time":
                        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", v):
                            raise ValueError
                    elif f.kind == "choice" and v not in f.options:
                        raise ValueError
                    elif f.kind == "member":
                        if self.get("family_members", int(v))["archived"]:
                            raise ValueError
                    elif f.kind == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
                        raise ValueError
                    elif f.kind in ("number", "money"):
                        if not re.fullmatch(r"-?\d{1,10}(\.\d{1,4})?", v):
                            raise ValueError
                        if f.kind == "money" and (v.startswith("-") or len(v.partition(".")[2]) > 2):
                            raise ValueError
                    elif f.kind in ("photo", "document"):
                        if not self.storage.attachment(v).is_file():
                            raise ValueError
                except (TypeError, ValueError):
                    raise FieldError(f.key, f"Check {f.title.lower()} and try again.") from None
            data[f.key] = v
        if table == "family_members" and data["dob"] > date.today().isoformat():
            raise FieldError("dob", "Date of birth must be today or earlier.")
        if table == "medicines" and data["end"] and data["end"] < data["start"]:
            raise FieldError("end", "End date must be on or after the start date.")
        if table == "health_measurements" and data["title"] == "Blood pressure" and not data["diastolic"]:
            raise FieldError("diastolic", "Enter both blood pressure values. Use Value for systolic.")
        if table == "health_measurements" and data["title"] == "Other" and not data["detail"]:
            raise FieldError("detail", "Enter the name of the other measurement.")
        if table == "prescriptions":
            if not medicine_lines:
                raise ValueError("Add at least one medicine to the prescription record.")
            lines = []
            for position, item in enumerate(medicine_lines, 1):
                line = tuple(str(item.get(k) or "").strip() for k,_ in MEDICINE_LINE)
                if not line[0]:
                    raise ValueError(f"Enter the medicine name for item {position}.")
                if any(len(v) > (40000 if k == "directions" else 500) for (k,_),v in zip(MEDICINE_LINE,line)):
                    raise ValueError(f"Medicine {position} has a field that is too long.")
                lines.append(line)
        with self.conn:
            action = "Updated" if ident is not None else "Added"
            if ident is None:
                if table == "family_members":
                    data["uid"] = "AYU-" + uuid.uuid4().hex[:12].upper()
                names = ", ".join(data)
                marks = ", ".join("?" for _ in data)
                ident = self.conn.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(data.values())).lastrowid
            else:
                self.get(table, ident)
                assignments = ", ".join(f"{key}=?" for key in data)
                self.conn.execute(f"UPDATE {table} SET {assignments} WHERE id=?", (*data.values(), ident))
            self.audit(action, table, ident)
            if table == "medicines":
                self.medicine_snapshot(ident, action)
            elif table == "prescriptions":
                self.conn.execute("DELETE FROM prescription_items WHERE prescription_id=?", (ident,))
                self.conn.executemany("""INSERT INTO prescription_items
                    (prescription_id,position,name,strength,dose,frequency,duration,quantity,directions)
                    VALUES (?,?,?,?,?,?,?,?,?)""", [(ident, i, *line) for i,line in enumerate(lines)])
        return ident

    def medicine_snapshot(self, ident, action):
        row = self.get("medicines", ident)
        self.conn.execute("INSERT INTO medicine_history(medicine_id,member_id,action,snapshot) VALUES (?,?,?,?)",
                          (ident, row["member_id"], action, json.dumps(row, ensure_ascii=False)))

    def remove(self, table, ident):
        if table == "family_members":
            raise ValueError("Archive family profiles to keep their records.")
        with self.conn:
            self.get(table, ident)
            if table == "medicines":
                self.medicine_snapshot(ident, "Deleted")
            self.conn.execute(f"DELETE FROM {table} WHERE id=?", (ident,))
            self.audit("Deleted", table, ident)

    def discard_unused_attachment(self, relative):
        if relative and not self.conn.execute(
            "SELECT 1 FROM documents WHERE file=? UNION ALL SELECT 1 FROM family_members WHERE photo=? LIMIT 1",
            (relative, relative)).fetchone():
            self.storage.attachment(relative).unlink(missing_ok=True)

    def archive(self, ident, archived=True):
        with self.conn:
            self.get("family_members", ident)
            self.conn.execute("UPDATE family_members SET archived=? WHERE id=?", (int(archived), ident))
            self.audit("Archived" if archived else "Reactivated", "family_members", ident)

    def close(self):
        self.conn.close()


def file_hash(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class DateEntry(QWidget):
    def __init__(self, value):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(value)
        self.edit.setPlaceholderText("YYYY-MM-DD")
        row.addWidget(self.edit)
        row.addWidget(button("Calendar", self.pick))
        self.setFocusProxy(self.edit)

    def pick(self):
        popup = QDialog(self)
        popup.setWindowTitle("Choose a date")
        box = QVBoxLayout(popup)
        cal = QCalendarWidget()
        value = QDate.fromString(self.edit.text(), Qt.DateFormat.ISODate)
        if value.isValid():
            cal.setSelectedDate(value)
        box.addWidget(cal)
        box.addWidget(button("Use date", popup.accept, True))
        cal.activated.connect(lambda _: popup.accept())
        if popup.exec():
            self.edit.setText(cal.selectedDate().toString(Qt.DateFormat.ISODate))


class FileEntry(QWidget):
    def __init__(self, stored, photo, storage):
        super().__init__()
        self.stored, self.photo, self.source = stored, photo, None
        self.storage = storage
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        if photo:
            self.thumbnail = QLabel()
            self.thumbnail.setFixedSize(44, 44)
            self.thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(self.thumbnail)
        self.caption = label("Saved attachment" if stored else "No file selected", "muted")
        self.caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.caption, 1)
        browse = button("Browse…", self.browse)
        row.addWidget(browse)
        self.setFocusProxy(browse)
        if photo:
            self.clear_btn = button("Clear", self.clear)
            row.addWidget(self.clear_btn)
            self.update_photo()

    def update_photo(self):
        path = self.source or (self.storage.attachment(self.stored) if self.stored else None)
        reader = QImageReader(str(path)) if path else None
        if reader and reader.size().isValid():
            reader.setAutoTransform(True)
            reader.setScaledSize(reader.size().scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatio))
            pix = QPixmap.fromImage(reader.read())
        else:
            pix = QPixmap()
        self.thumbnail.setPixmap(self.storage.icon("My Family").pixmap(28,28) if pix.isNull() else pix)
        self.clear_btn.setEnabled(bool(path))

    def clear(self):
        self.stored, self.source = "", None
        self.caption.setText("No file selected")
        self.caption.setToolTip("")
        self.update_photo()

    def browse(self):
        images = "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff"
        path, _ = QFileDialog.getOpenFileName(self, "Select file", "", f"Supported files ({images}{'' if self.photo else ' *.pdf'})",
                                              options=QFileDialog.Option.DontUseNativeDialog)
        if path:
            self.source = Path(path)
            self.caption.setText(self.source.name)
            self.caption.setToolTip(self.source.name)
            if self.photo:
                self.update_photo()


class PrescriptionLines(QFrame):
    def __init__(self, db, member_picker, ident=None):
        super().__init__()
        self.setObjectName("panel")
        self.db, self.member_picker = db, member_picker
        self.items = db.prescription_lines(ident) if ident is not None else []
        box = QVBoxLayout(self)
        box.addWidget(label("Medicines on this record", "section"))
        self.table = make_table()
        self.table.setAccessibleName("Medicines on this prescription")
        self.table.setMinimumHeight(125)
        box.addWidget(self.table)
        actions = AdaptiveGrid(((0,2),(540,4)))
        box.addWidget(actions)
        self.add_btn = button("Add medicine", lambda: self.line_dialog(), True)
        self.saved_btn = button("Use saved medicines", self.choose_saved)
        self.edit_btn = button("Edit medicine", lambda: self.line_dialog(self.table.currentRow()))
        self.remove_btn = button("Remove", self.remove_line)
        for item in (self.add_btn,self.saved_btn,self.edit_btn,self.remove_btn):
            actions.add(item)
        self.table.itemDoubleClicked.connect(lambda item: self.line_dialog(item.row()))
        self.table.itemSelectionChanged.connect(self.controls)
        self.member_picker.currentIndexChanged.connect(self.controls)
        self.redraw()

    def controls(self):
        selected = bool(self.table.selectedItems())
        self.edit_btn.setEnabled(selected)
        self.remove_btn.setEnabled(selected)
        member_selected = self.member_picker.currentData() is not None
        self.add_btn.setEnabled(member_selected)
        self.saved_btn.setEnabled(member_selected)
        self.member_picker.setEnabled(not self.items)
        self.member_picker.setToolTip("Remove all medicines before changing family member." if self.items else "")

    def redraw(self, select=None):
        fill_table(self.table, [caption for _,caption in MEDICINE_LINE],
                   [[item.get(key,"") for key,_ in MEDICINE_LINE] for item in self.items])
        if self.items and select is not None:
            self.table.selectRow(min(select,len(self.items)-1))
        self.controls()

    def line_dialog(self, index=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add medicine" if index is None else "Edit medicine")
        fit_window(dialog, 490, 480)
        box = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        form = QFormLayout(content)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        initial = {} if index is None else self.items[index]
        fields = {}
        for key,caption in MEDICINE_LINE:
            if key == "directions":
                edit = QTextEdit()
                edit.setPlainText(initial.get(key,""))
            else:
                edit = QLineEdit(initial.get(key,""))
                edit.setMaxLength(500)
            edit.setAccessibleName(caption)
            fields[key] = edit
            form.addRow(caption + (" *" if key == "name" else ""), edit)
        scroll.setWidget(content)
        box.addWidget(scroll,1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setObjectName("primary")
        save.setEnabled(bool(fields["name"].text().strip()))
        fields["name"].textChanged.connect(lambda value: save.setEnabled(bool(value.strip())))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        box.addWidget(buttons)
        fields["name"].setFocus()
        if dialog.exec():
            item = {k:(v.toPlainText() if k=="directions" else v.text()).strip() for k,v in fields.items()}
            if index is None:
                index = len(self.items)
                self.items.append(item)
            else:
                self.items[index] = item
            self.redraw(index)

    def choose_saved(self):
        member = self.member_picker.currentData()
        if member is None:
            return
        rows = self.db.rows("medicines", member)
        if not rows:
            QMessageBox.information(self, "Saved medicines", "This member has no saved medicines. Use Add medicine to enter one.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Choose saved medicines")
        fit_window(dialog, 510, 450)
        box = QVBoxLayout(dialog)
        box.addWidget(label(self.member_picker.currentText(),"section"))
        all_items = QCheckBox("Select all medicines")
        box.addWidget(all_items)
        choices = QListWidget()
        for row in rows:
            item = QListWidgetItem(" · ".join(v for v in (row["title"], row["dose"], row["frequency"], row["status"]) if v))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            choices.addItem(item)
        box.addWidget(choices,1)
        def select_all(checked):
            choices.blockSignals(True)
            for i in range(choices.count()):
                choices.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            choices.blockSignals(False)
            selection_changed()
        all_items.clicked.connect(select_all)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Add selected")
        ok.setEnabled(False)
        def selection_changed():
            count = sum(choices.item(i).checkState()==Qt.CheckState.Checked for i in range(choices.count()))
            ok.setEnabled(count > 0)
            all_items.setChecked(count==choices.count())
        choices.itemChanged.connect(selection_changed)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        box.addWidget(buttons)
        if dialog.exec():
            first = len(self.items)
            for i, row in enumerate(rows):
                if choices.item(i).checkState() == Qt.CheckState.Checked:
                    self.items.append(self.from_saved(row))
            self.redraw(first)

    @staticmethod
    def from_saved(row):
        return {"name":row["title"], "dose":row["dose"], "frequency":row["frequency"],
                "duration":f"{row['start']} to {row['end']}" if row["end"] else "", "directions":row["instructions"]}

    def remove_line(self):
        index = self.table.currentRow()
        if index >= 0:
            self.items.pop(index)
            self.redraw(index)


class Editor(QDialog):
    def __init__(self, db, table, row=None, member=None, parent=None):
        super().__init__(parent)
        self.db, self.table, self.row = db, table, row or {}
        caption = ("Edit family member" if row else "Add family member") if table == "family_members" else (
            ("Edit record" if row else "Add record") + " · " + MODULES[table].title)
        if table == "prescriptions":
            caption = "Edit prescription record" if row else "New prescription record"
        self.setWindowTitle(caption)
        fit_window(self, 750, 760 if table=="prescriptions" else min(770, 240 + len(MODULES[table].fields) * 52))
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 12)
        box.setSpacing(10)
        heading = action_bar(box)
        icon = QLabel()
        section = "My Family" if table == "family_members" else "Health Center" if table in HEALTH else "My Records"
        icon.setPixmap(db.storage.icon(section).pixmap(26,26))
        heading.addWidget(icon)
        heading.addWidget(label(caption, "heading"), 1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        host = QWidget()
        host.setObjectName("formBody")
        groups = QVBoxLayout(host)
        groups.setContentsMargins(0, 0, 4, 0)
        groups.setSpacing(10)
        self.widgets = {}
        fields = {f.key: f for f in MODULES[table].fields}
        for f in MODULES[table].fields:
            default = date.today().isoformat() if f.default == "today" else f.default
            value = self.row.get(f.key, default)
            if f.kind in ("member", "choice"):
                w = QComboBox()
                w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                w.setMinimumContentsLength(8)
                if f.kind == "member":
                    for m in db.rows("family_members"):
                        w.addItem(f"{m['name']} · {m['uid']}", m["id"])
                    if not member and not value:
                        w.setPlaceholderText("Select a family member")
                        w.setCurrentIndex(-1)
                    else:
                        w.setCurrentIndex(w.findData(value or member))
                else:
                    w.addItems(f.options)
                    w.setCurrentText(value)
            elif f.kind == "date":
                w = DateEntry(value)
            elif f.kind in ("photo", "document"):
                w = FileEntry(value, f.kind == "photo", db.storage)
            elif f.kind == "memo":
                w = QTextEdit()
                w.setPlainText(value)
                w.setMaximumHeight(84)
            else:
                w = QLineEdit(value)
                w.setMaxLength(500)
                if f.kind == "time":
                    w.setPlaceholderText("HH:MM (24-hour clock)")
            self.widgets[f.key] = w
        sections = (
            ("Profile", ("name", "relationship", "gender", "blood_group", "dob", "photo")),
            ("Contact details", ("phone", "email", "address", "emergency")),
            ("Personal notes", ("notes",)),
        ) if table == "family_members" else (("", tuple(fields)),)
        for title, keys in sections:
            card = panel()
            body = QVBoxLayout(card)
            body.setContentsMargins(16, 12, 16, 16)
            if title:
                body.addWidget(label(title, "section"))
            grid = AdaptiveGrid(((0,1),(510,2)))
            body.addWidget(grid)
            for key in keys:
                f, w = fields[key], self.widgets[key]
                group = QWidget()
                field_layout = QVBoxLayout(group)
                field_layout.setContentsMargins(0,0,0,0)
                field_layout.setSpacing(4)
                field_label = label(f.title + (" *" if f.required else ""), "fieldLabel")
                field_label.setBuddy(w.focusProxy() or w)
                w.setAccessibleName(f.title)
                if w.focusProxy():
                    w.focusProxy().setAccessibleName(f.title)
                field_layout.addWidget(field_label)
                field_layout.addWidget(w)
                grid.add(group, full=f.kind in ("photo","document","memo") or key == "emergency")
            groups.addWidget(card)
        if table == "prescriptions":
            self.lines = PrescriptionLines(db, self.widgets["member_id"], self.row.get("id"))
            groups.addWidget(self.lines)
        groups.addStretch()
        self.scroll.setWidget(host)
        box.addWidget(self.scroll, 1)
        self.error = label("", "formError")
        self.error.hide()
        self.invalid_widget = None
        box.addWidget(self.error)
        footer = action_bar(box)
        footer.addWidget(label("* Required", "muted"), 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        save_button.setObjectName("primary")
        save_button.setDefault(True)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=self.save)
        self.widgets[next(iter(fields))].setFocus()

    def save(self):
        imported = []
        self.error.hide()
        if self.invalid_widget:
            self.invalid_widget.setProperty("invalid", False)
            self.invalid_widget.style().polish(self.invalid_widget)
            self.invalid_widget = None
        try:
            data = {}
            for f in MODULES[self.table].fields:
                w = self.widgets[f.key]
                if f.kind == "member":
                    value = w.currentData()
                elif f.kind == "choice":
                    value = w.currentText()
                elif f.kind == "date":
                    value = w.edit.text()
                elif f.kind == "memo":
                    value = w.toPlainText()
                elif f.kind in ("document", "photo"):
                    value = w.stored
                    if w.source:
                        group = {"Medical": "medical", "Prescription": "prescriptions", "Report": "reports", "Bill": "reports"}.get(data.get("category"), "personal")
                        value = self.db.storage.import_file(w.source, group, f.kind == "photo")
                        imported.append(value)
                else:
                    value = w.text()
                data[f.key] = value
            self.saved_id = self.db.save(self.table, data, self.row.get("id"),
                                         medicine_lines=self.lines.items if self.table=="prescriptions" else None)
            for field in ("photo", "file"):
                if self.row.get(field) and self.row[field] != data.get(field):
                    self.db.discard_unused_attachment(self.row[field])
            self.accept()
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.error.setText(str(exc))
            self.error.show()
            if isinstance(exc, FieldError):
                field = self.widgets[exc.key]
                self.invalid_widget = field.focusProxy() or field
                self.invalid_widget.setProperty("invalid", True)
                self.invalid_widget.style().polish(self.invalid_widget)
                self.invalid_widget.setFocus()
                self.scroll.ensureWidgetVisible(field)
        finally:
            for relative in imported:
                self.db.discard_unused_attachment(relative)


def make_table():
    grid = QTableWidget()
    grid.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    grid.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    grid.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    grid.setAlternatingRowColors(True)
    grid.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
    grid.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
    grid.setShowGrid(False)
    grid.verticalHeader().hide()
    grid.verticalHeader().setDefaultSectionSize(32)
    grid.horizontalHeader().setStretchLastSection(True)
    return grid


def fill_table(grid, headers, rows):
    grid.clear()
    grid.setColumnCount(len(headers))
    grid.setHorizontalHeaderLabels(headers)
    grid.setRowCount(len(rows))
    for i, cells in enumerate(rows):
        for j, value in enumerate(cells):
            item = QTableWidgetItem(str(value or ""))
            grid.setItem(i, j, item)
    grid.resizeColumnsToContents()
    for i in range(len(headers)):
        grid.setColumnWidth(i, min(310, max(90, grid.columnWidth(i))))


class Page(QWidget):
    def __init__(self, window, title, subtitle=""):
        super().__init__()
        self.setObjectName("page")
        self.main_window, self.db = window, window.db
        if title in ("My Family", "Health Center", "My Records"):
            outer = QVBoxLayout(self)
            outer.setContentsMargins(0,0,0,0)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            body.setObjectName("page")
            scroll.setWidget(body)
            outer.addWidget(scroll)
        else:
            body = self
        self.box = QVBoxLayout(body)
        self.box.setContentsMargins(22, 18, 22, 16)
        self.box.setSpacing(10)
        self.header = action_bar(self.box)
        self.header.addWidget(label(title, "heading"), 1)
        if subtitle:
            self.box.addWidget(label(subtitle, "muted"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.width() < 650:
            self.box.setContentsMargins(12, 10, 12, 10)
            self.box.setSpacing(7)
        else:
            self.box.setContentsMargins(22, 18, 22, 16)
            self.box.setSpacing(10)


def action_bar(layout):
    row = QHBoxLayout()
    layout.addLayout(row)
    return row


def confirm(parent, title, message):
    return QMessageBox.question(parent, title, message, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


class FamilyPage(Page):
    def __init__(self, window):
        super().__init__(window, "My Family")
        toolbar = action_bar(self.box)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search family members")
        toolbar.addWidget(self.search, 1)
        self.archived = QCheckBox("Archived profiles")
        toolbar.addWidget(self.archived)
        self.header.addWidget(button("Add member", self.add, True))
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search family members")
        self.grid = make_table()
        self.box.addWidget(self.grid)
        self.count = label("", "muted")
        self.box.addWidget(self.count)
        actions = action_bar(self.box)
        self.view_btn = button("View profile", self.view)
        self.edit_btn = button("Edit", self.edit)
        self.archive_btn = button("Archive", self.archive)
        for w in (self.view_btn, self.edit_btn, self.archive_btn):
            actions.addWidget(w)
        actions.addStretch()
        self.search.textChanged.connect(self.refresh)
        self.archived.toggled.connect(self.refresh)
        self.grid.itemDoubleClicked.connect(lambda *_: self.view())
        self.grid.itemSelectionChanged.connect(self.selection)
        self.items = []

    def refresh(self):
        self.items = self.db.rows("family_members", search=self.search.text(), archived=self.archived.isChecked())
        columns = MODULES["family_members"].columns
        fill_table(self.grid, [column_title("family_members", c) for c in columns], [[r[c] for c in columns] for r in self.items])
        self.count.setText(f"{len(self.items)} profiles" if self.items else "No matching profiles." if self.search.text() or self.archived.isChecked() else "Add your first family member to start recording household information.")
        self.archive_btn.setText("Reactivate" if self.archived.isChecked() else "Archive")
        self.selection()

    def selection(self):
        selected = self.grid.currentRow() >= 0 and bool(self.grid.selectedItems())
        self.view_btn.setEnabled(selected)
        self.edit_btn.setEnabled(selected and not self.archived.isChecked())
        self.archive_btn.setEnabled(selected)

    def add(self):
        editor = Editor(self.db, "family_members", parent=self)
        if editor.exec():
            self.archived.setChecked(False)
            self.search.clear()
            self.refresh()
            self.grid.selectRow(next(i for i, r in enumerate(self.items) if r["id"] == editor.saved_id))

    def edit(self):
        if Editor(self.db, "family_members", self.items[self.grid.currentRow()], parent=self).exec():
            self.refresh()

    def archive(self):
        row = self.items[self.grid.currentRow()]
        archive = not row["archived"]
        if confirm(self, "Archive profile" if archive else "Reactivate profile",
                   f"Archive {row['name']} and pause their reminders? Their records will be kept." if archive else f"Reactivate {row['name']}?"):
            self.db.archive(row["id"], archive)
            self.refresh()

    def view(self):
        self.profile(self.items[self.grid.currentRow()]["id"])

    def profile(self, ident):
        row = self.db.get("family_members", ident)
        dialog = QDialog(self)
        dialog.setWindowTitle("Family profile")
        fit_window(dialog, 560, 570)
        box = QVBoxLayout(dialog)
        top = action_bar(box)
        if row["photo"]:
            pix = QPixmap(str(self.db.storage.attachment(row["photo"])))
            if not pix.isNull():
                photo = QLabel()
                photo.setPixmap(pix.scaled(80, 80, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                top.addWidget(photo)
        top.addWidget(label(row["name"], "heading"), 1)
        box.addWidget(label(row["uid"] + (" · Archived" if row["archived"] else ""), "sub"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        details = QWidget()
        form = QFormLayout(details)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for f in MEMBER_FIELDS:
            if f.key not in ("name", "photo") and row[f.key]:
                form.addRow(f.title, label(row[f.key]))
        scroll.setWidget(details)
        box.addWidget(scroll, 1)
        if not row["archived"]:
            for section in ("Health Center", "My Records"):
                def visit(name=section):
                    dialog.accept()
                    self.main_window.open_member_section(name, ident)
                box.addWidget(button(section, visit))
        box.addWidget(button("Reports & exports", lambda: ReportsDialog(self.db,ident,dialog).exec()))
        box.addWidget(button("Close", dialog.reject))
        dialog.exec()


def display_details(parent, caption, pairs):
    dialog = QDialog(parent)
    dialog.setWindowTitle(caption)
    fit_window(dialog, 530, 460)
    box = QVBoxLayout(dialog)
    box.addWidget(label(caption, "section"))
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    body = QWidget()
    form = QFormLayout(body)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    for title, value in pairs:
        if value != "" and value is not None:
            text = label(value)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(title, text)
    scroll.setWidget(body)
    box.addWidget(scroll)
    box.addWidget(button("Close", dialog.accept))
    dialog.exec()


class MeasurementPlot(QWidget):
    def __init__(self, points, unit):
        super().__init__()
        self.points, self.unit = points, unit
        self.setMinimumSize(270, 160)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        left, top, right, bottom = 78, 28, self.width()-54, self.height()-44
        values = [v for _, a, b in self.points for v in (a,b) if v is not None]
        lo, hi = min(values), max(values)
        if lo == hi:
            lo, hi = lo-1, hi+1
        days = [item[0].toordinal() for item in self.points]
        p.setPen(QColor("#587166"))
        p.drawText(8, 17, self.unit)
        for i in range(5):
            y = int(bottom - i * (bottom-top)/4)
            p.setPen(QColor("#dbe7df"))
            p.drawLine(left,y,right,y)
            p.setPen(QColor("#486457"))
            p.drawText(3, y+5, f"{lo + i*(hi-lo)/4:.4g}")
        p.drawText(left-30, bottom+24, self.points[0][0].isoformat())
        if days[-1] != days[0]:
            p.drawText(right-45, bottom+24, self.points[-1][0].isoformat())
        for idx, color in ((1, "#197b57"), (2, "#90692b")):
            last = None
            p.setPen(QPen(QColor(color), 2))
            for day_value, point in zip(days, self.points):
                val = point[idx]
                if val is None:
                    continue
                x = left + int((day_value-days[0])*(right-left)/max(1, days[-1]-days[0]))
                y = bottom - int((val-lo)*(bottom-top)/(hi-lo))
                if last:
                    p.drawLine(*last,x,y)
                p.drawEllipse(x-3,y-3,6,6)
                last = x,y
        p.end()


class RecordPage(Page):
    def __init__(self, window, name, tables):
        super().__init__(window, name)
        self.tables = tables
        row = action_bar(self.box)
        self.module = QComboBox()
        self.module.setAccessibleName("Record type")
        self.module.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.module.setMinimumContentsLength(8)
        for table in tables:
            self.module.addItem(MODULES[table].title, table)
        self.members = QComboBox()
        self.members.setAccessibleName("Filter by family member")
        self.members.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.members.setMinimumContentsLength(8)
        row.addWidget(self.module, 1)
        row.addWidget(self.members, 1)
        self.add_btn = button("Add record", self.add, True)
        self.header.addWidget(self.add_btn)
        filters = action_bar(self.box)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search these records")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search records")
        filters.addWidget(self.search, 1)
        self.category = QComboBox()
        self.category.setAccessibleName("Filter records")
        filters.addWidget(self.category)
        self.grid = make_table()
        self.box.addWidget(self.grid, 1)
        self.status = label("", "muted")
        self.box.addWidget(self.status)
        self.record_actions = AdaptiveGrid(((0,2), (385,3), (520,4), (740,6)))
        self.box.addWidget(self.record_actions)
        self.view_btn = button("View", self.view)
        self.edit_btn = button("Edit", self.edit)
        self.delete_btn = button("Delete…", self.remove)
        self.extra = button("", self.extra_action)
        self.open_btn = button("Open file", self.open_file)
        for w in (self.view_btn, self.edit_btn, self.delete_btn, self.extra, self.open_btn):
            self.record_actions.add(w)
        self.new_rx_btn = button("New prescription", self.new_prescription)
        self.record_actions.add(self.new_rx_btn)
        self.record_actions.add(button("Reports & exports", lambda: ReportsDialog(self.db, self.members.currentData(), self).exec()))
        self.module.currentIndexChanged.connect(self.change_module)
        self.members.currentIndexChanged.connect(self.reload)
        self.search.textChanged.connect(self.reload)
        self.category.currentIndexChanged.connect(self.reload)
        self.grid.itemDoubleClicked.connect(lambda *_: self.view())
        self.grid.itemSelectionChanged.connect(self.selection)
        self.items = []
        self.change_module()

    @property
    def table(self):
        return self.module.currentData()

    def change_module(self):
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("All categories", "")
        filter_field = next((f for f in MODULES[self.table].fields if f.key in ("category", "status") and f.kind == "choice"), None)
        self.category_key = filter_field.key if filter_field else ""
        if filter_field:
            self.category.setItemText(0, "All " + ("statuses" if filter_field.key == "status" else "categories"))
            for value in filter_field.options:
                self.category.addItem(value, value)
        self.category.setVisible(bool(filter_field))
        self.category.blockSignals(False)
        self.search.clear()
        self.refresh()

    def refresh(self):
        member = self.members.currentData()
        self.members.blockSignals(True)
        self.members.clear()
        self.members.addItem("All family members", None)
        for row in self.db.rows("family_members"):
            self.members.addItem(f"{row['name']} · {row['uid']}", row["id"])
        self.members.setCurrentIndex(max(0, self.members.findData(member)))
        self.members.blockSignals(False)
        self.reload()

    def reload(self):
        self.items = self.db.rows(self.table, self.members.currentData(), self.search.text())
        if self.category_key and self.category.currentData():
            self.items = [r for r in self.items if r[self.category_key] == self.category.currentData()]
        cols = ("member_name", *MODULES[self.table].columns)
        fill_table(self.grid, [column_title(self.table, col) for col in cols], [[r[col] for col in cols] for r in self.items])
        self.add_btn.setEnabled(self.members.count() > 1)
        self.add_btn.setText("New prescription" if self.table=="prescriptions" else "Add medicine" if self.table=="medicines" else "Add record")
        self.view_btn.setText("Preview PDF" if self.table=="prescriptions" else "View")
        info = f"{len(self.items)} records" if self.items else ("Add a member in My Family to create a record." if self.members.count() <= 1 else "No matching records.")
        if self.table == "expenses" and self.items:
            today = date.today().isoformat()
            month, year = (sum(Decimal(r["amount"]) for r in self.items if r["day"].startswith(prefix)) for prefix in (today[:7], today[:4]))
            info += f"   •   This month {month:,.2f}   •   This year {year:,.2f}"
        self.status.setText(info)
        self.open_btn.setVisible(self.table == "documents")
        self.new_rx_btn.setVisible(self.table == "medicines")
        self.new_rx_btn.setEnabled(self.members.count() > 1)
        extras = {"documents":"Preview", "health_measurements":"Chart", "appointments":"Calendar", "important_dates":"Calendar", "medicines":"Change history", "prescriptions":"Export PDF"}
        self.extra.setVisible(self.table in extras)
        self.extra.setText(extras.get(self.table, ""))
        self.record_actions.reflow(True)
        self.selection()

    def selection(self):
        selected = bool(self.grid.selectedItems())
        for w in (self.view_btn, self.edit_btn, self.delete_btn, self.open_btn):
            w.setEnabled(selected)
        self.extra.setEnabled(selected or self.table in ("appointments", "important_dates"))

    def current(self):
        return self.items[self.grid.currentRow()]

    def new_prescription(self):
        medicine = self.current() if self.grid.selectedItems() else None
        member = medicine["member_id"] if medicine else self.members.currentData()
        editor = Editor(self.db, "prescriptions", member=member, parent=self)
        if medicine:
            editor.lines.items.append(PrescriptionLines.from_saved(medicine))
            editor.lines.redraw(0)
        if editor.exec():
            self.module.setCurrentIndex(self.module.findData("prescriptions"))
            self.members.setCurrentIndex(self.members.findData(editor.widgets["member_id"].currentData()))
            self.search.clear()
            self.reload()
            for i, row in enumerate(self.items):
                if row["id"] == editor.saved_id:
                    self.grid.selectRow(i)
                    break

    def add(self):
        if Editor(self.db, self.table, member=self.members.currentData(), parent=self).exec():
            self.reload()

    def edit(self):
        if Editor(self.db, self.table, self.current(), parent=self).exec():
            self.reload()

    def remove(self):
        row = self.current()
        if confirm(self, "Delete record", f"Delete “{row.get('title', '')}” from {row['member_name']}'s records?"):
            self.db.remove(self.table, row["id"])
            if self.table == "documents":
                self.db.discard_unused_attachment(row["file"])
            self.reload()

    def view(self):
        row = self.current()
        if self.table == "prescriptions":
            with tempfile.TemporaryDirectory(dir=self.db.storage.exports) as tmp:
                path = Reports(self.db).prescription_pdf(row["id"], Path(tmp))
                preview(self,path,row["title"])
            return
        pairs = [(f.title, row["member_name"] if f.kind == "member" else row[f.key]) for f in MODULES[self.table].fields if f.kind != "document"]
        display_details(self, MODULES[self.table].title, pairs)

    def extra_action(self):
        if self.table in ("appointments", "important_dates"):
            CalendarDialog(self.db, self.members.currentData(), self).exec()
            return
        row = self.current()
        if self.table == "documents":
            preview(self, self.db.storage.attachment(row["file"]), row["title"])
        elif self.table == "prescriptions":
            path = Reports(self.db).prescription_pdf(row["id"])
            self.status.setText(f"Saved {path.name} in the exports folder.")
            preview(self,path,row["title"])
        elif self.table == "medicines":
            entries = self.db.conn.execute("SELECT at,action,snapshot FROM medicine_history WHERE medicine_id=? ORDER BY id DESC", (row["id"],))
            pairs = []
            for at, action, snapshot in entries:
                data = json.loads(snapshot)
                pairs.append((at+" UTC", f"{action} · {data['title']} · {data['dose']} · {data['frequency']} · {data['status']}"))
            display_details(self, "Medicine change history", pairs)
        elif self.table == "health_measurements":
            fields = ("title", "unit") if row["title"] != "Other" else ("title", "detail", "unit")
            entries = [r for r in self.db.rows(self.table, row["member_id"]) if all(r[k] == row[k] for k in fields)]
            points = [(date.fromisoformat(r["day"]), float(r["value"]), float(r["diastolic"]) if r["title"] == "Blood pressure" else None) for r in reversed(entries)]
            dialog = QDialog(self)
            dialog.setWindowTitle("Measurement history")
            fit_window(dialog, 640, 380)
            box = QVBoxLayout(dialog)
            box.addWidget(label(f"{row['member_name']} · {row['detail'] if row['title']=='Other' else row['title']}", "section"))
            if row["title"] == "Blood pressure":
                box.addWidget(label("Green · systolic     Brown · diastolic", "muted"))
            box.addWidget(MeasurementPlot(points, row["unit"]), 1)
            box.addWidget(button("Close", dialog.accept))
            dialog.exec()

    def open_file(self):
        path = self.db.storage.attachment(self.current()["file"])
        if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            raise OSError("Windows could not open the stored document.")


@dataclass(frozen=True)
class Event:
    key: str
    member: int
    name: str
    kind: str
    title: str
    day: date
    time: str

    def line(self):
        return f"{self.day:%d %b}  {self.time}  ·  {self.name}  ·  {self.kind}: {self.title}"


class Schedule:
    def __init__(self, db):
        self.db = db

    def events(self, first, last, member=None):
        result = []

        def add(row, kind, title, when, clock="", yearly=False):
            if not when:
                return
            origin = date.fromisoformat(when)
            if yearly:
                dates = []
                for year in range(max(first.year, origin.year), last.year+1):
                    try:
                        dates.append(origin.replace(year=year))
                    except ValueError:
                        continue  # Leap-day events recur on actual leap days.
            else:
                dates = [origin]
            for day_value in dates:
                if first <= day_value <= last:
                    ident = row.get("member_id", row["id"])
                    name = row.get("member_name", row.get("name"))
                    key = f"{kind}/{row['id']}/{day_value.isoformat()}/{clock}"
                    result.append(Event(key, ident, name, kind, title, day_value, clock))

        for row in self.db.rows("family_members"):
            if member is None or row["id"] == member:
                add(row, "Birthday", row["name"], row["dob"], yearly=True)
        for row in self.db.rows("important_dates", member):
            add(row, "Important date", row["title"], row["day"], yearly=row["repeat"] == "Yearly")
        for row in self.db.rows("appointments", member):
            if row["status"] != "Cancelled":
                if row["status"] == "Scheduled":
                    add(row, "Appointment", row["title"], row["day"], row["time"])
                add(row, "Follow-up", row["title"], row["follow_up"])
        for row in self.db.rows("medicines", member):
            if row["status"] != "Active":
                continue
            add(row, "Refill", row["title"], row["refill"])
            if row["daily_time"]:
                current = max(first, date.fromisoformat(row["start"]))
                end = min(last, date.fromisoformat(row["end"])) if row["end"] else last
                while current <= end:
                    add(row, "Medicine reminder", row["title"], current.isoformat(), row["daily_time"])
                    current += timedelta(days=1)
        for table, field, kind in (("vaccinations","next_due","Vaccination"), ("personal_notes","expiry","Expiry")):
            for row in self.db.rows(table, member):
                add(row, kind, row["title"], row[field])
        return sorted(result, key=lambda e: (e.day, e.time, e.name.casefold(), e.kind))

    def pending(self, now):
        today = now.date()
        prefix = today.isoformat()
        seen = {r[0] for r in self.db.conn.execute("SELECT event_key FROM reminders WHERE instr(event_key,?)>0", ("/"+prefix+"/",))}
        return [e for e in self.events(today,today) if e.time <= now.strftime("%H:%M") and e.key not in seen]

    def acknowledge(self, events):
        with self.db.conn:
            self.db.conn.executemany("INSERT OR IGNORE INTO reminders(event_key,member_id) VALUES (?,?)", [(e.key,e.member) for e in events])


class CalendarDialog(QDialog):
    def __init__(self, db, member, parent):
        super().__init__(parent)
        self.setWindowTitle("Family calendar")
        fit_window(self, 550, 520)
        self.schedule, self.member = Schedule(db), member
        box = QVBoxLayout(self)
        box.addWidget(label("Family calendar", "section"))
        self.calendar = QCalendarWidget()
        box.addWidget(self.calendar)
        self.events = QListWidget()
        box.addWidget(self.events, 1)
        box.addWidget(button("Close", self.accept))
        self.calendar.currentPageChanged.connect(self.month)
        self.calendar.selectionChanged.connect(self.show_day)
        self.month(self.calendar.yearShown(), self.calendar.monthShown())

    def month(self, year, month):
        first = date(year, month, 1)
        end = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        self.data = self.schedule.events(first, end, self.member)
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#126a4d"))
        fmt.setBackground(QColor("#d8eddf"))
        fmt.setFontWeight(QFont.Weight.Bold)
        for e in self.data:
            self.calendar.setDateTextFormat(QDate(e.day.year,e.day.month,e.day.day), fmt)
        self.show_day()

    def show_day(self):
        self.events.clear()
        day_value = self.calendar.selectedDate().toPython()
        for e in self.data:
            if e.day == day_value:
                self.events.addItem(e.line())
        if not self.events.count():
            self.events.addItem("No events scheduled for this day.")


def preview(parent, path, title):
    if not path.is_file():
        raise ValueError("The stored file is missing. Restore it from a household backup.")
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    fit_window(dialog, 760, 640)
    box = QVBoxLayout(dialog)
    if path.suffix.lower() == ".pdf":
        doc = QPdfDocument(dialog)
        source = QFile(str(path))
        if not source.open(QIODevice.OpenModeFlag.ReadOnly):
            raise OSError("Unable to read the stored PDF.")
        doc.load(source)
        if doc.error() != QPdfDocument.Error.None_:
            source.close()
            raise ValueError("Preview is unavailable for this PDF. Use Open file to view it in Windows.")
        view = QPdfView()
        view.setDocument(doc)
        view.setPageMode(QPdfView.PageMode.MultiPage)
        view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        box.addWidget(view, 1)
    else:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        if reader.size().isValid():
            reader.setScaledSize(reader.size().boundedTo(QSize(1600, 1400)))
        image = reader.read()
        if image.isNull():
            raise ValueError("This image could not be previewed.")
        viewport = QScrollArea()
        viewport.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture = QLabel()
        picture.setPixmap(QPixmap.fromImage(image))
        viewport.setWidget(picture)
        box.addWidget(viewport, 1)
    box.addWidget(button("Close", dialog.accept))
    dialog.exec()
    if path.suffix.lower() == ".pdf":
        doc.close()
        source.close()
    dialog.deleteLater()


class Dashboard(Page):
    def __init__(self, window):
        super().__init__(window, "Dashboard", TAGLINE)
        self.header.addWidget(button("Reports", lambda: ReportsDialog(self.db,self.family.currentData(),self).exec()))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.body.setObjectName("page")
        self.layout_body = QVBoxLayout(self.body)
        self.layout_body.setContentsMargins(0, 0, 4, 0)
        self.layout_body.setSpacing(12)
        scroll.setWidget(self.body)
        self.box.addWidget(scroll)
        self.tiles = []
        self.stats = AdaptiveGrid(((0,1),(265,2),(695,4)))
        self.layout_body.addWidget(self.stats)
        for name, section in (("Family members","My Family"), ("Appointments","Health Center"),
                              ("Active medicines","Health Center"), ("Reminders","My Records")):
            card = panel()
            box = QVBoxLayout(card)
            top = action_bar(box)
            top.addWidget(label(name, "fieldLabel"), 1)
            symbol = QLabel()
            symbol.setPixmap(window.storage.icon(section).pixmap(18,18))
            top.addWidget(symbol)
            val = label("0", "stat")
            box.addWidget(val)
            self.tiles.append(val)
            self.stats.add(card)
        self.scope = label("Appointments and reminders cover the next 30 days.", "muted")
        self.layout_body.addWidget(self.scope)
        heads = action_bar(self.layout_body)
        heads.addWidget(label("Family overview", "section"))
        heads.addStretch()
        heads.addWidget(button("My Family", lambda: self.main_window.navigate("My Family")))
        self.family = QComboBox()
        self.family.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        picker = action_bar(self.layout_body)
        picker.addWidget(self.family, 1)
        self.profile_btn = button("Open profile", self.open_profile)
        picker.addWidget(self.profile_btn)
        self.family.currentIndexChanged.connect(self.filter_member)
        self.feed_grid = AdaptiveGrid(((0,1),(590,2)))
        self.layout_body.addWidget(self.feed_grid)
        self.feeds = {}
        for title in ("Upcoming schedule", "Important dates", "Recent health records", "Recent documents", "Recent expenses"):
            card = panel()
            box = QVBoxLayout(card)
            box.addWidget(label(title, "section"))
            lines = label("", "muted")
            lines.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            box.addWidget(lines, 1)
            self.feeds[title] = lines
            self.feed_grid.add(card)
        self.layout_body.addStretch()

    def open_profile(self):
        self.main_window.pages["My Family"].profile(self.family.currentData())

    def refresh(self):
        member = self.family.currentData()
        self.family.blockSignals(True)
        self.family.clear()
        self.family.addItem("Whole household", None)
        for row in self.db.rows("family_members"):
            self.family.addItem(f"{row['name']} · {row['uid']}", row["id"])
        self.family.setCurrentIndex(max(0, self.family.findData(member)))
        self.family.blockSignals(False)
        self.filter_member()

    def filter_member(self):
        member = self.family.currentData()
        self.profile_btn.setEnabled(member is not None)
        today = date.today()
        now = datetime.now().strftime("%H:%M")
        upcoming = [e for e in Schedule(self.db).events(today, today+timedelta(days=29), member)
                    if e.day > today or not e.time or e.time >= now]
        counts = (len(self.db.rows("family_members")), sum(e.kind == "Appointment" for e in upcoming),
                  sum(r["status"] == "Active" for r in self.db.rows("medicines", member)), len(upcoming))
        for tile, value in zip(self.tiles, counts):
            tile.setText(str(value))
        self.set_feed("Upcoming schedule", [e.line() for e in upcoming if e.kind not in ("Birthday","Important date","Expiry")], "No upcoming health events.")
        self.set_feed("Important dates", [e.line() for e in upcoming if e.kind in ("Birthday","Important date","Expiry")], "No upcoming important dates.")
        recent = []
        for table in HEALTH:
            for row in self.db.rows(table, member):
                recent.append((row["created_at"],row["id"], f"{row.get('day',row.get('start',''))}  ·  {row['member_name']}  ·  {row['title']}"))
        recent.sort(reverse=True)
        self.set_feed("Recent health records", [t[2] for t in recent], "No health records yet.")
        for title, table in (("Recent documents","documents"), ("Recent expenses","expenses")):
            rows = sorted(self.db.rows(table, member), key=lambda r:(r["created_at"],r["id"]), reverse=True)
            self.set_feed(title, [f"{r['day']}  ·  {r['member_name']}  ·  {r['title']}" + (f"  ·  {r['amount']}" if table=="expenses" else "") for r in rows], "No entries yet.")

    def set_feed(self, title, items, empty):
        self.feeds[title].setText("\n".join(items[:4]) or empty)


class Backups:
    def __init__(self, db):
        self.db, self.storage = db, db.storage

    @staticmethod
    def references(conn):
        return {r[0] for r in conn.execute("SELECT file FROM documents UNION SELECT photo FROM family_members WHERE photo<>''")}

    @staticmethod
    def schema(conn):
        return {r[0]: r[1] for r in conn.execute("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}

    def create(self, purpose="manual"):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = self.storage.backups / f"AyuPMS-{purpose}-{stamp}.zip"
        with tempfile.TemporaryDirectory(dir=self.storage.db) as temp:
            dbfile = Path(temp) / "ayupms.db"
            with closing(sqlite3.connect(dbfile)) as snap:
                self.db.conn.backup(snap)
                if snap.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Database integrity check failed.")
                refs = self.references(snap)
            archive = Path(temp) / "backup.zip"
            digests = {"ayupms.db": file_hash(dbfile)}
            with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
                z.write(dbfile, "ayupms.db")
                for relative in sorted(refs):
                    path = self.storage.attachment(relative)
                    digest = file_hash(path)
                    if digest != path.stem:
                        raise ValueError("An attachment failed its integrity check. The backup was cancelled.")
                    name = "documents/" + relative
                    digests[name] = digest
                    z.write(path, name)
                z.writestr("manifest.json", json.dumps({"format":"AyuPMS/1","sha256":digests}))
            if dest.exists():
                raise FileExistsError("A backup with this timestamp already exists.")
            archive.rename(dest)
        return dest

    def unpack(self, source, folder):
        with zipfile.ZipFile(source) as z:
            items = z.infolist()
            names = {item.filename for item in items}
            if len(names) != len(items) or not {"manifest.json","ayupms.db"}.issubset(names):
                raise ValueError("This file is not an AyuPMS household backup.")
            if z.getinfo("manifest.json").file_size > 16 * 1024 * 1024:
                raise ValueError("Invalid backup manifest size.")
            manifest = json.loads(z.read("manifest.json"))
            if not isinstance(manifest, dict) or manifest.get("format") != "AyuPMS/1" or not isinstance(manifest.get("sha256"), dict):
                raise ValueError("Unsupported backup format.")
            digests = manifest["sha256"]
            if set(digests) != names - {"manifest.json"}:
                raise ValueError("The backup contents differ from its manifest.")
            if sum(i.file_size for i in items) > shutil.disk_usage(folder).free:
                raise OSError("Insufficient space to validate this backup.")
            for name, expected in digests.items():
                if name != "ayupms.db":
                    if not name.startswith("documents/"):
                        raise ValueError("Unexpected backup file.")
                    attachment = self.storage.attachment(name[len("documents/"):])
                    if attachment.stem != expected:
                        raise ValueError("Attachment identity mismatch.")
                dest = folder / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(name) as infile, dest.open("xb") as out:
                    shutil.copyfileobj(infile, out)
                if file_hash(dest) != expected:
                    raise ValueError("Backup checksum validation failed.")
        snap_path = folder / "ayupms.db"
        with closing(sqlite3.connect(snap_path)) as snap:
            snap.execute("PRAGMA trusted_schema=OFF")
            expected = self.schema(self.db.conn)
            version = snap.execute("PRAGMA user_version").fetchone()[0]
            if version == 1:
                current_only = {"prescriptions", "idx_prescriptions_member", "prescription_items"}
                expected = {k:v for k,v in expected.items() if k not in current_only}
            if self.schema(snap) != expected:
                raise ValueError("The backup schema does not match this version of AyuPMS.")
            if version == 1:
                Database.upgrade_v1(snap)
            Database.check_schema(snap)
            if snap.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or snap.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("The backup database is damaged.")
            if not Security(snap).configured():
                raise ValueError("The backup has no configured master password.")
            refs = self.references(snap)
            if {"documents/"+r for r in refs} != set(digests)-{"ayupms.db"}:
                raise ValueError("The backup and its document index differ.")
        return refs

    def restore(self, source, authorize):
        with tempfile.TemporaryDirectory(dir=self.storage.db) as temp:
            folder = Path(temp)
            refs = self.unpack(source, folder)
            with closing(sqlite3.connect(folder / "ayupms.db")) as snap:
                if not authorize(Security(snap)):
                    return None
                safety = self.create("before-restore")
                for relative in refs:
                    dest = self.storage.attachment(relative)
                    if dest.exists():
                        if file_hash(dest) != dest.stem:
                            raise ValueError("A stored attachment conflicts with the backup. Your household was preserved.")
                    else:
                        (folder / "documents" / relative).rename(dest)
                # SQLite commits the copied pages together; the live connection stays valid.
                snap.backup(self.db.conn)
            with self.db.conn:
                self.db.audit("Restored", "database", None)
            return safety


REPORTS = {
    "Family member profiles": ("family_members",),
    "Individual health summary": HEALTH,
    "Medical history": ("health_conditions","allergies","medical_history","doctor_visits","medical_notes","health_measurements"),
    "Medicine list": ("medicines",),
    "Prescription history": ("prescriptions",),
    "Vaccination history": ("vaccinations",),
    "Appointment history": ("appointments",),
    "Medical document index": ("documents",),
    "Medical expenses": ("expenses",),
    "Household expenses": ("expenses",),
    "Family information": ("family_members","emergency_contacts","personal_notes","important_dates"),
}


def pdf_text(value):
    return html.escape(str(value)).replace("\n","<br>")


def write_pdf(path, title, subtitle, body, medicine_table=None):
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(path))
    printer.setResolution(144)
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageMargins(QMarginsF(16,12,16,12), QPageLayout.Unit.Millimeter)
    printer.setDocName(title)
    printer.setCreator(NAME)
    rect = printer.pageLayout().paintRectPixels(printer.resolution())
    width, height = rect.width(), rect.height()
    header, footer = 83, 55
    body_height = height-header-footer
    stylesheet = """
        h1 {font-size:21pt;color:#183e30;margin:4pt 0 3pt;}
        h2 {font-size:13pt;color:#155c45;margin:11pt 0 3pt;}
        h3 {font-size:11pt;color:#204a39;margin:8pt 0 2pt;}
        p {font-size:10pt;color:#233d31;margin:2pt 0;}
        p.meta {color:#466253;margin:0 0 8pt;} b {color:#234735;}
    """
    def document(extra=""):
        doc = QTextDocument()
        doc.documentLayout().setPaintDevice(printer)
        doc.setDocumentMargin(0)
        doc.setDefaultFont(QFont("Segoe UI", 10))
        doc.setDefaultStyleSheet(stylesheet)
        doc.setHtml(f"<h1>{pdf_text(title)}</h1><p class='meta'>{pdf_text(subtitle)}</p>{body}{extra}")
        doc.setPageSize(QSizeF(width,body_height))
        return doc

    if medicine_table is None:
        documents = [document()]
    else:
        # Fit complete medicine rows before printing so directions stay with the
        # medicine. A single exceptionally long entry can occupy several pages.
        table_head, rows, notes = medicine_table
        documents, pending = [], []
        for row in rows:
            trial = document(table_head + "".join([*pending,row]) + "</tbody></table>")
            if pending and trial.pageCount()>1:
                documents.append(document(table_head + "".join(pending) + "</tbody></table>"))
                pending = []
            pending.append(row)
        final_table = table_head + "".join(pending) + "</tbody></table>"
        last = document(final_table)
        if notes:
            combined = document(final_table + notes)
            if combined.pageCount() > last.pageCount():
                documents.append(last)
                last = document(notes)
            else:
                last = combined
        documents.append(last)
    pages = [(doc,i) for doc in documents for i in range(doc.pageCount())]
    count = len(pages)
    painter = QPainter()
    if not painter.begin(printer):
        raise OSError("Unable to create the PDF.")
    try:
        for page,(doc,local_page) in enumerate(pages):
            if page and not printer.newPage():
                raise OSError("Unable to write the next PDF page.")
            painter.setPen(QColor("#155c45"))
            painter.setFont(QFont("Segoe UI",15,QFont.Weight.Bold))
            painter.drawText(QRectF(0,0,width,52),Qt.AlignmentFlag.AlignVCenter,NAME)
            painter.setFont(QFont("Segoe UI",9))
            painter.drawText(QRectF(0,0,width,52),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,
                             "Exported " + date.today().isoformat())
            painter.setPen(QColor("#bdd4c6"))
            painter.drawLine(0,60,width,60)
            painter.save()
            painter.translate(0,header-local_page*body_height)
            page_rect = QRectF(0,local_page*body_height,width,body_height)
            painter.setClipRect(page_rect)
            doc.drawContents(painter,page_rect)
            painter.restore()
            painter.setPen(QColor("#bdd4c6"))
            painter.drawLine(0,height-footer+8,width,height-footer+8)
            painter.setPen(QColor("#405c4c"))
            foot = QRectF(0,height-footer+12,width,footer-12)
            painter.drawText(foot,Qt.AlignmentFlag.AlignVCenter,"Personal & family records")
            painter.drawText(foot,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,f"Page {page+1} of {count}")
    finally:
        painter.end()
    if not path.is_file() or path.stat().st_size==0:
        raise OSError("The PDF could not be saved.")


class Reports:
    def __init__(self, db):
        self.db = db

    def entries(self, report, member):
        for table in REPORTS[report]:
            rows = self.db.rows(table, member) if table != "family_members" else ([self.db.get(table,member)] if member else self.db.rows(table))
            for r in rows:
                if report == "Medical expenses" and r["category"] in ("Personal","Household"):
                    continue
                name = r.get("member_name",r.get("name"))
                fields = [(f.title, str(r[f.key])) for f in MODULES[table].fields if f.kind not in ("photo","member","document") and r[f.key]]
                if table == "prescriptions":
                    for i, item in enumerate(self.db.prescription_lines(r["id"]),1):
                        line_fields = [(caption,item[key]) for key,caption in MEDICINE_LINE if item[key]]
                        yield "Prescription medicines",name,r["id"],[*fields,("Item",str(i)),*line_fields]
                    continue
                if table == "family_members":
                    fields.insert(0, ("Member ID",r["uid"]))
                yield MODULES[table].title, name, r["id"], fields

    def prescription_pdf(self, ident, folder=None):
        row = self.db.get("prescriptions",ident)
        person = self.db.get("family_members",row["member_id"])
        items = self.db.prescription_lines(ident)
        body = [f"<h2>{pdf_text(row['title'])}</h2>",
                f"<p><b>Family member</b> &nbsp; {pdf_text(person['name'])} &nbsp; ({pdf_text(person['uid'])})</p>",
                f"<p><b>Record date</b> &nbsp; {pdf_text(row['day'])}</p>"]
        if row["doctor"]:
            body.append(f"<p><b>Recorded prescriber</b> &nbsp; {pdf_text(row['doctor'])}</p>")
        table_head = f"<h2>Medicines ({len(items)})</h2><table width='100%' cellspacing='0' cellpadding='6'><thead><tr>"
        for width,caption in ((28,"Medicine"),(36,"Recorded regimen"),(36,"Directions")):
            table_head += f"<th width='{width}%' bgcolor='#dcece2' align='left'>{caption}</th>"
        table_head += "</tr></thead><tbody>"
        rows = []
        for i,item in enumerate(items,1):
            shade = "#ffffff" if i%2 else "#f2f7f4"
            medicine = f"<b>{i}. {pdf_text(item['name'])}</b>"
            if item["strength"]:
                medicine += "<br>" + pdf_text(item["strength"])
            regimen = "<br>".join(f"<b>{caption}</b> &nbsp; {pdf_text(item[key])}"
                                  for key,caption in MEDICINE_LINE[2:-1] if item[key])
            cells = (medicine, regimen, pdf_text(item["directions"]))
            rows.append("<tr>" + "".join(f"<td valign='top' bgcolor='{shade}'>{v}</td>" for v in cells) + "</tr>")
        notes = f"<h2>Record notes</h2><p>{pdf_text(row['notes'])}</p>" if row["notes"] else ""
        folder = self.db.storage.exports if folder is None else folder
        name = f"Prescription-{ident}-{datetime.now():%Y%m%d-%H%M%S-%f}.pdf"
        dest = folder / name
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / name
            write_pdf(staged,"Prescription record","Household-entered medication record", "".join(body), (table_head,rows,notes))
            staged.rename(dest)
        return dest

    def export(self, report, member, fmt, folder=None):
        if fmt not in ("PDF","CSV"):
            raise ValueError("Choose PDF or CSV.")
        records = list(self.entries(report,member))
        if not records:
            raise ValueError("There are no matching records to export.")
        folder = self.db.storage.exports if folder is None else folder
        name = report.replace(" ", "-") + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "." + fmt.lower()
        target = folder / name
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / name
            if fmt == "CSV":
                headers = list(dict.fromkeys(key for _,_,_,fields in records for key,_ in fields))
                def safe_cell(value):
                    return "'" + value if value.lstrip().startswith(("=","+","-","@")) else value
                with staged.open("x", newline="", encoding="utf-8-sig") as out:
                    writer = csv.writer(out)
                    writer.writerow(["Section","Family member","Record ID",*headers])
                    for section,person,ident,fields in records:
                        data = dict(fields)
                        writer.writerow([section,safe_cell(person),ident,*[safe_cell(data.get(h,"")) for h in headers]])
            else:
                content = []
                for section,person,ident,fields in records:
                    content.append(f"<h2>{pdf_text(person)} &nbsp;·&nbsp; {pdf_text(section)}</h2>")
                    for k,v in fields:
                        content.append(f"<p><b>{pdf_text(k)}</b> &nbsp; {pdf_text(v)}</p>")
                scope = self.db.get("family_members",member)["name"] if member else "Whole household"
                write_pdf(staged, report, scope, "".join(content))
            staged.rename(target)
        return target


class ReportsDialog(QDialog):
    def __init__(self, db, member, parent):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Reports & exports")
        fit_window(self, 480, 355)
        box = QVBoxLayout(self)
        box.addWidget(label("Reports & exports", "section"))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        box.addLayout(form)
        self.report, self.member, self.fmt = QComboBox(), QComboBox(), QComboBox()
        self.member.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.report.addItems(list(REPORTS))
        self.member.addItem("Whole household", None)
        for r in db.rows("family_members") + db.rows("family_members", archived=True):
            self.member.addItem(f"{r['name']} · {r['uid']}" + (" (archived)" if r["archived"] else ""), r["id"])
        self.member.setCurrentIndex(max(0,self.member.findData(member)))
        self.fmt.addItems(("PDF","CSV"))
        for caption,w in (("Report",self.report),("Family member",self.member),("Format",self.fmt)):
            form.addRow(caption,w)
        self.feedback = label("", "muted")
        box.addWidget(self.feedback)
        actions = action_bar(box)
        self.preview_btn = button("Preview PDF",self.preview_pdf)
        actions.addWidget(self.preview_btn)
        actions.addWidget(button("Export report", self.export, True))
        self.fmt.currentTextChanged.connect(lambda value: self.preview_btn.setEnabled(value=="PDF"))
        box.addWidget(button("Open exports folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(db.storage.exports)))))
        box.addWidget(button("Close", self.accept))

    def preview_pdf(self):
        try:
            with tempfile.TemporaryDirectory(dir=self.db.storage.exports) as tmp:
                path = Reports(self.db).export(self.report.currentText(),self.member.currentData(),"PDF",Path(tmp))
                preview(self,path,self.report.currentText())
        except (OSError,ValueError,sqlite3.Error) as exc:
            self.feedback.setText(str(exc))

    def export(self):
        try:
            out = Reports(self.db).export(self.report.currentText(),self.member.currentData(),self.fmt.currentText())
            self.feedback.setText(f"Saved {out.name} in the exports folder.")
        except (OSError,ValueError,sqlite3.Error) as exc:
            self.feedback.setText(str(exc))


class SettingsPage(Page):
    def __init__(self, window):
        super().__init__(window, "Settings")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("page")
        box = QVBoxLayout(body)
        box.setContentsMargins(0,0,4,0)
        pref = panel()
        prefs = QFormLayout(pref)
        prefs.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        prefs.addRow(label("Preferences", "section"))
        self.idle = QSpinBox()
        self.idle.setRange(1,240)
        self.idle.setSuffix(" minutes")
        self.backup = QComboBox()
        self.backup.addItems(("Manual only","Daily","Weekly"))
        self.appearance = QComboBox()
        self.appearance.addItems(("Comfortable","Compact"))
        self.notifications = QCheckBox("Show local reminders while unlocked")
        self.doctor = QLineEdit()
        self.doctor.setMaxLength(500)
        self.doctor.setPlaceholderText("Name and phone, if applicable")
        for caption,w in (("Lock after inactivity",self.idle),("Automatic backup",self.backup),("Display density",self.appearance),
                          ("Reminders",self.notifications),("Household doctor or clinic",self.doctor)):
            prefs.addRow(caption,w)
        prefs.addRow(button("Save preferences", self.save, True))
        box.addWidget(pref)
        data = panel()
        group = QVBoxLayout(data)
        group.addWidget(label("Household data", "section"))
        folder = QLineEdit(str(self.db.storage.root))
        folder.setReadOnly(True)
        folder.setCursorPosition(0)
        folder.setAccessibleName("Household data folder")
        folder.setToolTip(str(self.db.storage.root))
        group.addWidget(folder)
        for caption,func in (("Back up now",self.manual_backup),("Restore a backup…",self.restore),
                              ("Open backups folder",lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.db.storage.backups)))),
                              ("Change master password",self.password)):
            group.addWidget(button(caption,func))
        box.addWidget(data)
        about = panel()
        info = QVBoxLayout(about)
        info.addWidget(label("About AyuPMS", "section"))
        info.addWidget(label(SUBTITLE+"\n"+TAGLINE))
        info.addWidget(label("Household records stay on this PC. The master password locks the app. The database, documents, exports and backups are unencrypted. Anyone with access to the files can read them. Keep backups and your recovery key somewhere private.", "muted"))
        box.addWidget(about)
        box.addStretch()
        scroll.setWidget(body)
        self.box.addWidget(scroll)
        self.feedback = label("", "muted")
        self.box.addWidget(self.feedback)

    def refresh(self):
        self.idle.setValue(self.main_window.idle_minutes())
        self.backup.setCurrentText(self.db.setting("backup","Manual only"))
        self.appearance.setCurrentText(self.db.setting("density","Comfortable"))
        self.notifications.setChecked(self.db.setting("reminders","on") == "on")
        self.doctor.setText(self.db.setting("doctor"))

    def save(self):
        self.db.settings({"idle":str(self.idle.value()), "backup":self.backup.currentText(),
                          "density":self.appearance.currentText(), "reminders":"on" if self.notifications.isChecked() else "off",
                          "doctor":self.doctor.text().strip()})
        theme(QApplication.instance(),self.appearance.currentText()=="Compact")
        self.feedback.setText("Preferences saved.")

    def manual_backup(self):
        path = Backups(self.db).create()
        self.db.settings({"last_backup":date.today().isoformat()})
        self.feedback.setText(f"Backup saved as {path.name}.")

    def restore(self):
        selected, _ = QFileDialog.getOpenFileName(self,"Select household backup",str(self.db.storage.backups),"AyuPMS backups (*.zip)",
                                                  options=QFileDialog.Option.DontUseNativeDialog)
        if not selected:
            return

        def authorize(security):
            value, ok = QInputDialog.getText(self,"Unlock backup","Master password or recovery key for this backup",QLineEdit.EchoMode.Password)
            if not ok:
                return False
            if not (security.verify(value) or security.verify(value,True)):
                raise ValueError("The supplied credential does not match this backup.")
            return confirm(self,"Replace household records?",
                           "Replace this household with the selected backup and its sign-in credentials? A backup of the current household will be saved first.")

        result = Backups(self.db).restore(Path(selected),authorize)
        if result:
            self.feedback.setText(f"Household restored. Previous household saved as {result.name}.")
            self.main_window.after_restore()

    def password(self):
        if AuthDialog(Security(self.db.conn),self.db.storage,"change",self).exec():
            self.feedback.setText("Master password changed. Your recovery key still works.")


class MainWindow(Shell):
    def __init__(self, storage, db):
        super().__init__(storage)
        self.db = db
        self.locked = True
        self.alert = None
        self.last_input = time.monotonic()
        self.last_backup_attempt = 0
        self.side.addWidget(button("Lock AyuPMS",self.lock))
        self.top_actions.addWidget(button("Lock", self.lock))
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.focus_search)
        self.idle_timer = QTimer(self)
        self.idle_timer.timeout.connect(self.check_idle)
        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.tick)
        QApplication.instance().installEventFilter(self)

    def focus_search(self):
        page = self.stack.currentWidget()
        if not self.locked and isinstance(page, (FamilyPage, RecordPage)):
            page.search.setFocus()
            page.search.selectAll()

    def build_pages(self):
        self.pages = {"Dashboard":Dashboard(self), "My Family":FamilyPage(self),
                      "Health Center":RecordPage(self,"Health Center",HEALTH),
                      "My Records":RecordPage(self,"My Records",RECORDS), "Settings":SettingsPage(self)}
        for page in self.pages.values():
            self.stack.addWidget(page)

    def login(self):
        dialog = AuthDialog(Security(self.db.conn),self.storage)
        if not dialog.exec():
            QApplication.instance().quit()
            return
        self.locked = False
        self.last_input = time.monotonic()
        if not self.pages:
            self.build_pages()
        theme(QApplication.instance(),self.db.setting("density")=="Compact")
        self.navigate("Dashboard")
        self.show()
        self.raise_()
        self.activateWindow()
        self.idle_timer.start(1000)
        self.tick_timer.start(30_000)
        QTimer.singleShot(250,self.tick)

    def lock(self):
        if self.locked:
            return
        self.locked = True
        self.idle_timer.stop()
        self.tick_timer.stop()
        app = QApplication.instance()
        dialogs = [w for w in app.topLevelWidgets() if isinstance(w,QDialog) and w.isVisible()]
        self.hide()
        for dialog in dialogs:
            dialog.reject()
        QTimer.singleShot(0,self.login)

    def eventFilter(self, obj, event):
        if not self.locked and event.spontaneous() and event.type() in (
            QEvent.Type.MouseButtonPress,QEvent.Type.MouseMove,QEvent.Type.KeyPress,QEvent.Type.Wheel,QEvent.Type.TouchBegin):
            self.last_input = time.monotonic()
        return super().eventFilter(obj,event)

    def idle_minutes(self):
        try:
            return min(240,max(1,int(self.db.setting("idle","10"))))
        except ValueError:
            return 10

    def check_idle(self):
        if not self.locked and time.monotonic()-self.last_input >= self.idle_minutes()*60:
            self.lock()

    def after_restore(self):
        for page in self.pages.values():
            self.stack.removeWidget(page)
            page.deleteLater()
        self.pages.clear()
        self.lock()

    def open_member_section(self, section, ident):
        self.navigate(section)
        page = self.pages[section]
        page.members.setCurrentIndex(page.members.findData(ident))

    def tick(self):
        if self.locked or QApplication.activeModalWidget():
            return
        try:
            self.automatic_backup()
            if self.stack.currentWidget() is self.pages.get("Dashboard"):
                self.pages["Dashboard"].filter_member()
            if self.alert is None and self.db.setting("reminders","on") == "on":
                schedule = Schedule(self.db)
                due = schedule.pending(datetime.now())
                if due:
                    dialog = QDialog(self)
                    self.alert = dialog
                    dialog.setWindowTitle("Household reminders")
                    fit_window(dialog, 520, 310)
                    box = QVBoxLayout(dialog)
                    box.addWidget(label("Household reminders", "section"))
                    listing = QListWidget()
                    listing.addItems([e.line() for e in due])
                    box.addWidget(listing)
                    box.addWidget(button("Acknowledge reminders",dialog.accept,True))
                    def done(result):
                        self.alert = None
                        if result == QDialog.DialogCode.Accepted and not self.locked:
                            schedule.acknowledge(due)
                        dialog.deleteLater()
                    dialog.finished.connect(done)
                    dialog.show()
        except (sqlite3.Error,OSError,ValueError,zipfile.BadZipFile) as exc:
            self.statusBar().showMessage(str(exc), 30000)

    def automatic_backup(self):
        interval = {"Daily":1,"Weekly":7}.get(self.db.setting("backup"))
        if interval is None or time.monotonic()-self.last_backup_attempt < 300 and self.last_backup_attempt:
            return
        today = date.today()
        previous = self.db.setting("last_backup")
        if not previous or (today-date.fromisoformat(previous)).days >= interval:
            self.last_backup_attempt = time.monotonic()
            Backups(self.db).create("automatic")
            self.db.settings({"last_backup":today.isoformat()})

    def closeEvent(self,event):
        self.locked = True
        self.tick_timer.stop()
        self.idle_timer.stop()
        QApplication.instance().quit()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(NAME)
    app.setOrganizationName("EllowDigital")
    app.setQuitOnLastWindowClosed(False)
    theme(app)
    db = lock = None
    def show_error(kind, exc, trace):
        message = QMessageBox()
        message.setIcon(QMessageBox.Icon.Warning)
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.setWindowTitle(NAME)
        message.setText(str(exc) or kind.__name__)
        message.exec()
    sys.excepthook = show_error
    try:
        storage = Storage()
        lock = QLockFile(str(storage.db / "ayupms.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise OSError("The household is already open, or the data folder is unavailable.")
        db = Database(storage)
        window = MainWindow(storage,db)
        QTimer.singleShot(0,window.login)
        return app.exec()
    except (OSError,ValueError,sqlite3.Error) as exc:
        show_error(type(exc),exc,None)
        return 1
    finally:
        if db:
            db.close()
        if lock and lock.isLocked():
            lock.unlock()


if __name__ == "__main__":
    sys.exit(main())

