"""Digonto Text - a plain text editor (the text editor of Digonto OS). PySide6 only.

Tabs, line numbers, find and replace (also with regular expressions), go to line, word wrap, zoom,
simple colouring for code and config files, keeps the file's encoding and line endings. Nothing goes online."""
try:
    from digonto_i18n import tr as _t
except ImportError:  # pragma: no cover
    def _t(s):
        return s

import codecs
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from PySide6.QtCore import QRect, QRegularExpression, QSize, Qt, QTimer
from PySide6.QtGui import (QAction, QColor, QFont, QFontDatabase, QKeySequence, QPainter, QSyntaxHighlighter,
                           QTextCharFormat, QTextCursor, QTextDocument, QTextFormat, QTextOption)
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QTabWidget, QTextEdit,
                               QVBoxLayout, QWidget)

import digonto_ui as ui

APP_NAME = "Digonto Text"
SLUG = "digonto-text"
VERSION = "1.0.21"
PAPER = "#120C28"
INK = "#F3EAF7"


# ====================================================================== colouring
class Highlighter(QSyntaxHighlighter):
    """light colouring for common file types - regular expressions only, fast"""

    def __init__(self, doc, lang):
        super().__init__(doc)
        self.rules = []
        self.lang = lang

        def f(color, bold=False, italic=False):
            x = QTextCharFormat()
            x.setForeground(QColor(color))
            if bold:
                x.setFontWeight(QFont.Bold)
            if italic:
                x.setFontItalic(True)
            return x
        kw, st, cm, num, key, tag = (f("#FF8FA3", True), f("#FFD08A"), f("#8F7BB0", italic=True), f("#FFB347"),
                                     f("#9ED0FF"), f("#FF8FA3"))
        words = {
            "python": "and as assert async await break class continue def del elif else except False finally for from "
                      "global if import in is lambda None nonlocal not or pass raise return True try while with yield",
            "shell": "if then else elif fi for while until do done case esac function in return local export set unset "
                     "echo exit source alias sudo",
            "c": "auto break case char const continue default do double else enum extern float for goto if int long "
                 "register return short signed sizeof static struct switch typedef union unsigned void volatile while "
                 "class public private protected new delete this true false null var let function import export from "
                 "async await try catch finally throw typeof instanceof interface package extends implements",
        }
        if lang in words:
            self.rules.append((QRegularExpression(r"\b(" + "|".join(words[lang].split()) + r")\b"), kw))
        if lang in ("python", "shell", "c", "json", "ini", "yaml"):
            self.rules.append((QRegularExpression(r"\b-?\d+(\.\d+)?\b"), num))
        if lang == "json":
            self.rules.append((QRegularExpression(r'"[^"\\]*(\\.[^"\\]*)*"\s*(?=:)'), key))
            self.rules.append((QRegularExpression(r"\b(true|false|null)\b"), kw))
        if lang in ("ini", "yaml"):
            self.rules.append((QRegularExpression(r"^\s*\[[^\]]+\]"), kw))
            self.rules.append((QRegularExpression(r"^\s*[\w.\-]+(?=\s*[=:])"), key))
        if lang in ("html", "xml"):
            self.rules.append((QRegularExpression(r"</?[\w:\-]+|/?>"), tag))
            self.rules.append((QRegularExpression(r"\b[\w:\-]+(?==)"), key))
        if lang == "markdown":
            self.rules.append((QRegularExpression(r"^#{1,6} .*"), kw))
            self.rules.append((QRegularExpression(r"\*\*[^*]+\*\*|__[^_]+__"), f(INK, True)))
            self.rules.append((QRegularExpression(r"`[^`]+`"), st))
            self.rules.append((QRegularExpression(r"\[[^\]]*\]\([^)]*\)"), key))
        if lang in ("python", "shell", "c", "json", "ini", "yaml", "html", "xml"):
            self.rules.append((QRegularExpression(r'"[^"\\\n]*(\\.[^"\\\n]*)*"|\'[^\'\\\n]*(\\.[^\'\\\n]*)*\''), st))
        if lang in ("python", "shell", "ini", "yaml"):
            self.rules.append((QRegularExpression(r"(^|\s)#.*" if lang != "ini" else r"^\s*[#;].*"), cm))
        if lang == "c":
            self.rules.append((QRegularExpression(r"//[^\n]*"), cm))
        if lang in ("html", "xml"):
            self.rules.append((QRegularExpression(r"<!--.*-->"), cm))
        self.block_comment = lang == "c"
        self.cm = cm

    def highlightBlock(self, text):
        for rx, fmt in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)
        if self.block_comment:              # /* ... */ over several lines
            self.setCurrentBlockState(0)
            start = 0 if self.previousBlockState() == 1 else text.find("/*")
            while start >= 0:
                end = text.find("*/", start + (0 if self.previousBlockState() == 1 and start == 0 else 2))
                if end < 0:
                    self.setCurrentBlockState(1)
                    self.setFormat(start, len(text) - start, self.cm)
                    break
                self.setFormat(start, end - start + 2, self.cm)
                start = text.find("/*", end + 2)


LANGS = {".py": "python", ".pyw": "python", ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".profile": "shell",
         ".bashrc": "shell", ".c": "c", ".h": "c", ".cpp": "c", ".hpp": "c", ".cc": "c", ".java": "c", ".js": "c",
         ".mjs": "c", ".ts": "c", ".css": "c", ".go": "c", ".rs": "c", ".kt": "c", ".swift": "c", ".cs": "c",
         ".php": "c", ".json": "json", ".ini": "ini", ".conf": "ini", ".cfg": "ini", ".desktop": "ini",
         ".service": "ini", ".toml": "ini", ".yml": "yaml", ".yaml": "yaml", ".html": "html", ".htm": "html",
         ".xml": "xml", ".svg": "xml", ".ui": "xml", ".md": "markdown", ".markdown": "markdown"}
LANG_NAMES = {"python": "Python", "shell": "Shell", "c": "Code", "json": "JSON", "ini": "Config", "yaml": "YAML",
              "html": "HTML", "xml": "XML", "markdown": "Markdown", None: "Plain text"}


def lang_for(path):
    if not path:
        return None
    base = os.path.basename(path).lower()
    ext = os.path.splitext(base)[1] or ("." + base.lstrip(".") if base.startswith(".") else "")
    return LANGS.get(ext)


# ====================================================================== editor with line numbers
class LineNumbers(QWidget):
    def __init__(self, ed):
        super().__init__(ed)
        self.ed = ed

    def sizeHint(self):
        return QSize(self.ed.number_width(), 0)

    def paintEvent(self, e):
        self.ed.paint_numbers(e)


class Editor(QPlainTextEdit):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.path = None
        self.encoding = "utf-8"
        self.bom = False
        self.newline = "\n"
        self.hl = None
        self.lang = None
        self.numbers = LineNumbers(self)
        self.setFrameShape(QPlainTextEdit.NoFrame)
        f = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        for fam in ("JetBrains Mono", "DejaVu Sans Mono", "Menlo", "Consolas"):
            if fam in QFontDatabase.families():
                f = QFont(fam)
                break
        f.setPointSizeF(win.font_size)
        self.setFont(f)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setStyleSheet(f"/*dg-keep*/ QPlainTextEdit{{background:{PAPER}; color:{INK}; border:none; padding:0;"
                           " selection-background-color:rgba(255,179,71,0.35); selection-color:#FFFFFF;}")
        self.blockCountChanged.connect(self.update_margin)
        self.updateRequest.connect(self.on_update)
        self.cursorPositionChanged.connect(self.highlight_line)
        self.update_margin()
        self.highlight_line()
        self.set_wrap(win.wrap)

    # ---- line numbers
    def number_width(self):
        if not self.win.show_numbers:
            return 0
        digits = len(str(max(1, self.blockCount())))
        return 22 + self.fontMetrics().horizontalAdvance("9") * max(3, digits)

    def update_margin(self, *_):
        self.setViewportMargins(self.number_width(), 0, 0, 0)

    def on_update(self, rect, dy):
        if dy:
            self.numbers.scroll(0, dy)
        else:
            self.numbers.update(0, rect.y(), self.numbers.width(), rect.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.numbers.setGeometry(QRect(cr.left(), cr.top(), self.number_width(), cr.height()))

    def paint_numbers(self, e):
        p = QPainter(self.numbers)
        p.fillRect(e.rect(), QColor("#0E0920"))
        b = self.firstVisibleBlock()
        n = b.blockNumber()
        top = round(self.blockBoundingGeometry(b).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(b).height())
        cur = self.textCursor().blockNumber()
        w = self.numbers.width() - 10
        h = self.fontMetrics().height()
        while b.isValid() and top <= e.rect().bottom():
            if b.isVisible() and bottom >= e.rect().top():
                p.setPen(QColor("#FFD08A") if n == cur else QColor("#6F5F8F"))
                p.drawText(0, top, w, h, Qt.AlignRight, str(n + 1))
            b = b.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(b).height())
            n += 1

    def highlight_line(self):
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(255, 255, 255, 12))
        sel.format.setProperty(QTextFormat.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        extra = [sel] + getattr(self, "_found", [])
        self.setExtraSelections(extra)
        self.win.update_status()

    def set_wrap(self, on):
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap)

    def set_language(self, lang):
        if self.hl is not None:
            self.hl.setDocument(None)
            self.hl = None
        if lang:
            self.hl = Highlighter(self.document(), lang)
        self.lang = lang

    # ---- typing help: keep the indent, Tab / Shift+Tab on several lines
    def keyPressEvent(self, e):
        k = e.key()
        cur = self.textCursor()
        if k in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            line = cur.block().text()
            indent = line[:len(line) - len(line.lstrip(" \t"))]
            if self.lang == "python" and line.rstrip().endswith(":"):
                indent += "    "
            super().keyPressEvent(e)
            self.insertPlainText(indent)
            return
        if k == Qt.Key_Tab and cur.hasSelection() and "\u2029" in cur.selectedText():
            self.indent_lines(1)
            return
        if k == Qt.Key_Backtab:
            self.indent_lines(-1)
            return
        if k == Qt.Key_Tab and self.win.spaces:
            self.insertPlainText(" " * (4 - cur.positionInBlock() % 4))
            return
        super().keyPressEvent(e)

    def indent_lines(self, d):
        cur = self.textCursor()
        a, z = cur.selectionStart(), cur.selectionEnd()
        doc = self.document()
        b, last = doc.findBlock(a), doc.findBlock(max(a, z - 1) if z > a else z)
        cur.beginEditBlock()
        while b.isValid():
            c = QTextCursor(b)
            if d > 0:
                c.insertText("    " if self.win.spaces else "\t")
            else:
                t = b.text()
                n = 1 if t.startswith("\t") else len(t) - len(t.lstrip(" ")) if t[:4].strip() == "" else 0
                n = min(n, 4)
                if n:
                    c.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor, n)
                    c.removeSelectedText()
            if b == last:
                break
            b = b.next()
        cur.endEditBlock()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.win.zoom(1 if e.angleDelta().y() > 0 else -1)
            return
        super().wheelEvent(e)

    def title(self):
        name = os.path.basename(self.path) if self.path else "Untitled"
        return ("* " if self.document().isModified() else "") + name


# ====================================================================== find bar
class FindBar(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("findbar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("/*dg-keep*/ QWidget#findbar{background:transparent; border-top:1px solid rgba(255,255,255,0.08);}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 6, 10, 6)
        v.setSpacing(6)
        r1 = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText(_t("Find"))
        self.find.textChanged.connect(lambda _: self.mark())
        self.find.returnPressed.connect(lambda: self.go(True))
        r1.addWidget(self.find, 1)
        for text, fn in (("Previous", lambda: self.go(False)), ("Next", lambda: self.go(True))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r1.addWidget(b)
        self.case = QCheckBox(_t("Match case"))
        self.word = QCheckBox(_t("Whole words"))
        self.regex = QCheckBox(_t("Regular expression"))
        for c in (self.case, self.word, self.regex):
            c.toggled.connect(lambda _: self.mark())
            r1.addWidget(c)
        self.count = QLabel("")
        self.count.setStyleSheet("color:#BBA6CF;")
        r1.addWidget(self.count)
        x = QPushButton("×")
        x.setFixedWidth(30)
        x.setToolTip(_t("Close (Esc)"))
        x.clicked.connect(self.close_bar)
        r1.addWidget(x)
        v.addLayout(r1)
        self.r2 = QWidget()
        r2 = QHBoxLayout(self.r2)
        r2.setContentsMargins(0, 0, 0, 0)
        self.repl = QLineEdit()
        self.repl.setPlaceholderText(_t("Replace with"))
        self.repl.returnPressed.connect(self.replace_one)
        r2.addWidget(self.repl, 1)
        for text, fn in (("Replace", self.replace_one), ("Replace all", self.replace_all)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r2.addWidget(b)
        v.addWidget(self.r2)
        self.hide()

    def open(self, replace=False):
        ed = self.win.ed()
        if ed is not None and ed.textCursor().hasSelection() and "\u2029" not in ed.textCursor().selectedText():
            self.find.setText(ed.textCursor().selectedText())
        self.r2.setVisible(replace)
        self.show()
        self.find.setFocus()
        self.find.selectAll()
        self.mark()

    def close_bar(self):
        self.hide()
        ed = self.win.ed()
        if ed is not None:
            ed._found = []
            ed.highlight_line()
            ed.setFocus()

    def pattern(self):
        t = self.find.text()
        if not t:
            return None
        rx = t if self.regex.isChecked() else QRegularExpression.escape(t)
        if self.word.isChecked():
            rx = r"\b" + rx + r"\b"
        opts = QRegularExpression.NoPatternOption if self.case.isChecked() else QRegularExpression.CaseInsensitiveOption
        q = QRegularExpression(rx, opts)
        return q if q.isValid() else None

    def mark(self):
        ed = self.win.ed()
        if ed is None:
            return
        q = self.pattern()
        ed._found = []
        n = 0
        if q is not None:
            doc = ed.document()
            c = doc.find(q, 0)
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(255, 179, 71, 70))
            while not c.isNull() and n < 5000:
                if not c.hasSelection():
                    break
                s = QTextEdit.ExtraSelection()
                s.cursor, s.format = c, fmt
                ed._found.append(s)
                n += 1
                c = doc.find(q, c)
        self.count.setText(f"{n} found" if self.find.text() else "")
        ed.highlight_line()

    def go(self, forward=True):
        ed = self.win.ed()
        q = self.pattern()
        if ed is None or q is None:
            return False
        flags = QTextDocument.FindFlags() if forward else QTextDocument.FindBackward
        c = ed.document().find(q, ed.textCursor(), flags)
        if c.isNull():                      # wrap around
            start = QTextCursor(ed.document())
            if not forward:
                start.movePosition(QTextCursor.End)
            c = ed.document().find(q, start, flags)
        if c.isNull():
            return False
        ed.setTextCursor(c)
        return True

    def replace_one(self):
        ed = self.win.ed()
        q = self.pattern()
        if ed is None or q is None:
            return
        c = ed.textCursor()
        if c.hasSelection() and q.match(c.selectedText()).hasMatch():
            c.insertText(self._replacement(c.selectedText(), q))
        self.go(True)
        self.mark()

    def _replacement(self, found, q):
        if not self.regex.isChecked():
            return self.repl.text()
        try:
            return re.sub(q.pattern(), self.repl.text().replace("$", "\\"), found,
                          flags=0 if self.case.isChecked() else re.I)
        except re.error:
            return self.repl.text()

    def replace_all(self):
        ed = self.win.ed()
        q = self.pattern()
        if ed is None or q is None:
            return
        doc = ed.document()
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        n = 0
        c = doc.find(q, 0)
        while not c.isNull() and c.hasSelection():
            c.insertText(self._replacement(c.selectedText(), q))
            n += 1
            c = doc.find(q, c)
        cur.endEditBlock()
        self.count.setText(f"{n} replaced")
        self.mark()


# ====================================================================== window
class Main(QMainWindow):
    def __init__(self, paths=()):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.icon = ui.app_icon(HERE, SLUG)
        self.setWindowIcon(self.icon)
        self.setAcceptDrops(True)
        self.font_size = 11.0
        self.wrap = True
        self.show_numbers = True
        self.spaces = True
        self.untitled = 0
        self.build_menu()

        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.setStyleSheet("QTabWidget::pane{border:none;} QTabWidget::tab-bar{left:10px; border:none;}"
                                " QTabBar{background:transparent; border:none;}"
                                " QTabBar::tab{padding:1px 2px 1px 12px; margin:8px 4px 0 0; min-width:60px; max-width:240px;}")
        self.tabs.currentChanged.connect(lambda _: self.on_tab())
        self._dgf = getattr(ui, "_dg_frame", None)
        if self._dgf is not None:
            self._plus = self._dgf.plus_after_tabs(self.tabs, self.new_tab, "New document (Ctrl+N)")
        else:
            self.tabs.setTabsClosable(True)
            self.tabs.tabCloseRequested.connect(self.close_tab)
        self.findbar = FindBar(self)
        self.rail = ui.Rail(
            [("new", "new", "New document (Ctrl+N)", self.new_tab),
             ("open", "open", "Open (Ctrl+O)", self.open_dialog),
             ("save", "save", "Save (Ctrl+S)", self.save),
             None,
             ("find", "search", "Find and replace (Ctrl+F)", lambda: self.findbar.open(False))],
            [("settings", "settings", "Settings and help", self.settings_menu)])
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self.rail)
        inner = QVBoxLayout()
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(0)
        inner.addWidget(self.tabs, 1)
        inner.addWidget(self.findbar)
        h.addLayout(inner, 1)
        v.addLayout(h, 1)
        self.status = QLabel("")
        self.status.setStyleSheet("color:#C9B6DA; padding:5px 12px; font-size:12px;")
        v.addWidget(self.status)
        hd = ui.make_header(APP_NAME, "Plain text", self.icon, self.about)
        ui.wrap_with_header(self, hd, body)
        ui.fit_window(self, 1000, 720)
        self.setMinimumSize(420, 300)
        opened = False
        for p in paths:
            if os.path.isfile(p) or not os.path.exists(p):
                opened = self.open_path(p) or opened
        if not opened:
            self.new_tab()

    # ------------------------------------------------------------------ menus
    def build_menu(self):
        mb = self.menuBar()

        def act(menu, text, fn, key=None, checkable=False, checked=False):
            a = QAction(text, self, checkable=checkable)
            if checkable:
                a.setChecked(checked)
                a.toggled.connect(fn)
            else:
                a.triggered.connect(lambda _=False: fn())
            if key:
                a.setShortcuts([QKeySequence(k) for k in (key if isinstance(key, (list, tuple)) else [key])])
            menu.addAction(a)
            return a
        fm = mb.addMenu(_t("File"))
        act(fm, "New", self.new_tab, "Ctrl+N")
        act(fm, "Open ...", self.open_dialog, "Ctrl+O")
        self.recent_menu = fm.addMenu(_t("Open recent"))
        self.recent_menu.aboutToShow.connect(self.fill_recent)
        fm.addSeparator()
        act(fm, "Save", self.save, "Ctrl+S")
        act(fm, "Save as ...", lambda: self.save(True), "Ctrl+Shift+S")
        act(fm, "Save all", self.save_all, "Ctrl+Alt+S")
        act(fm, "Reload from disk", self.reload)
        fm.addSeparator()
        enc = fm.addMenu(_t("Encoding (when saving)"))
        for e in ("UTF-8", "UTF-8 with BOM", "UTF-16", "Latin-1 (ISO-8859-1)", "Windows-1252"):
            enc.addAction(e, lambda e=e: self.set_encoding(e))
        le = fm.addMenu(_t("Line endings (when saving)"))
        le.addAction(_t("Linux / macOS (LF)"), lambda: self.set_newline("\n"))
        le.addAction(_t("Windows (CRLF)"), lambda: self.set_newline("\r\n"))
        fm.addSeparator()
        act(fm, "Print ...", self.print_it, "Ctrl+P")
        fm.addSeparator()
        act(fm, "Close tab", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        act(fm, "Exit", self.close, "Ctrl+Q")
        em = mb.addMenu(_t("Edit"))
        act(em, "Undo", lambda: self.ed() and self.ed().undo(), "Ctrl+Z")
        act(em, "Redo", lambda: self.ed() and self.ed().redo(), ["Ctrl+Shift+Z", "Ctrl+Y"])
        em.addSeparator()
        act(em, "Cut", lambda: self.ed() and self.ed().cut(), "Ctrl+X")
        act(em, "Copy", lambda: self.ed() and self.ed().copy(), "Ctrl+C")
        act(em, "Paste", lambda: self.ed() and self.ed().paste(), "Ctrl+V")
        act(em, "Select all", lambda: self.ed() and self.ed().selectAll(), "Ctrl+A")
        em.addSeparator()
        act(em, "Find ...", lambda: self.findbar.open(False), "Ctrl+F")
        act(em, "Find and replace ...", lambda: self.findbar.open(True), "Ctrl+H")
        act(em, "Find next", lambda: self.findbar.go(True), "F3")
        act(em, "Find previous", lambda: self.findbar.go(False), "Shift+F3")
        act(em, "Go to line ...", self.goto_line, ["Ctrl+G", "Ctrl+L"])
        em.addSeparator()
        act(em, "UPPERCASE", lambda: self.change_case(str.upper), "Ctrl+Shift+U")
        act(em, "lowercase", lambda: self.change_case(str.lower), "Ctrl+U")
        act(em, "Sort lines", self.sort_lines)
        act(em, "Duplicate line", self.duplicate_line, "Ctrl+D")
        act(em, "Delete line", self.delete_line, "Ctrl+Shift+K")
        act(em, "Comment / uncomment", self.toggle_comment, "Ctrl+/")
        act(em, "Remove spaces at line ends", self.trim_trailing)
        act(em, "Insert date and time", lambda: self.ed() and self.ed().insertPlainText(
            __import__("datetime").datetime.now().strftime("%d.%m.%Y %H:%M")), "F5")
        vm = mb.addMenu(_t("View"))
        act(vm, "Wrap long lines", self.set_wrap, "Alt+Z", checkable=True, checked=True)
        act(vm, "Line numbers", self.set_numbers, checkable=True, checked=True)
        act(vm, "Show spaces and tabs", self.set_whitespace, checkable=True)
        act(vm, "Tab key inserts spaces", lambda on: setattr(self, "spaces", on), checkable=True, checked=True)
        vm.addSeparator()
        act(vm, "Zoom in", lambda: self.zoom(1), ["Ctrl++", "Ctrl+="])
        act(vm, "Zoom out", lambda: self.zoom(-1), "Ctrl+-")
        act(vm, "Normal size", lambda: self.zoom(0), "Ctrl+0")
        vm.addSeparator()
        lm = vm.addMenu(_t("Colouring"))
        for lang, name in LANG_NAMES.items():
            lm.addAction(name, lambda lang=lang: self.ed() and (self.ed().set_language(lang), self.update_status()))
        ui.install_help_menu(self, APP_NAME, self.about)
        esc = QAction(self)
        esc.setShortcut(QKeySequence("Escape"))
        esc.triggered.connect(lambda: self.findbar.close_bar() if self.findbar.isVisible() else None)
        self.addAction(esc)

    def settings_menu(self):
        m = QMenu(self)
        for a in self.menuBar().actions():
            if a.menu():
                m.addMenu(a.menu())
        b = self.rail.button("settings")
        m.exec(b.mapToGlobal(b.rect().bottomLeft()))

    def fill_recent(self):
        self.recent_menu.clear()
        for p in ui.recent_paths(SLUG, 12):
            self.recent_menu.addAction(p, lambda p=p: self.open_path(p))
        if not self.recent_menu.actions():
            self.recent_menu.addAction(_t("(none yet)")).setEnabled(False)

    # ------------------------------------------------------------------ tabs
    def ed(self):
        return self.tabs.currentWidget()

    def editors(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def new_tab(self, ed=None):
        ed = ed or Editor(self)
        ed.document().modificationChanged.connect(lambda _m, e=ed: self.retitle(e))
        i = self.tabs.addTab(ed, ed.title())
        if self._dgf is not None:
            self._dgf.corner_close_tabs(self.tabs, self.close_tab)
        self.tabs.setCurrentIndex(i)
        ed.setFocus()
        return ed

    def retitle(self, ed):
        i = self.tabs.indexOf(ed)
        if i >= 0:
            self.tabs.setTabText(i, ed.title())
            self.tabs.setTabToolTip(i, ed.path or "not saved yet")
        if ed is self.ed():
            self.on_tab()

    def on_tab(self):
        ed = self.ed()
        name = ed.title() if ed is not None else ""
        fr = getattr(self, "_dg_frame", None)
        if fr is not None:
            fr.set_subtitle(name)
        self.setWindowTitle(f"{name} - {APP_NAME}" if name else APP_NAME)
        if self.findbar.isVisible():
            self.findbar.mark()
        self.update_status()

    def update_status(self):
        ed = self.ed()
        if ed is None or not hasattr(self, "status"):
            return
        c = ed.textCursor()
        sel = len(c.selectedText())
        enc = ed.encoding.upper().replace("UTF-8-SIG", "UTF-8 BOM")
        self.status.setText(f"Line {c.blockNumber() + 1}, column {c.positionInBlock() + 1}"
                            + (f"   ({sel} selected)" if sel else "")
                            + f"      {LANG_NAMES.get(getattr(ed, 'lang', None), 'Plain text')}      {enc}"
                            + f"      {'CRLF' if ed.newline == chr(13) + chr(10) else 'LF'}")

    def close_tab(self, i):
        ed = self.tabs.widget(i)
        if ed is None:
            return
        if not self.maybe_save(ed):
            return
        self.tabs.removeTab(i)
        ed.deleteLater()
        if self.tabs.count() == 0:
            self.new_tab()

    def maybe_save(self, ed):
        if not ed.document().isModified():
            return True
        self.tabs.setCurrentWidget(ed)
        name = os.path.basename(ed.path) if ed.path else "Untitled"
        r = QMessageBox.question(self, APP_NAME, f"Save the changes to “{name}”?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Cancel:
            return False
        if r == QMessageBox.Save:
            return self.save(ed=ed)
        return True

    # ------------------------------------------------------------------ files
    def open_dialog(self):
        ed = self.ed()
        start = os.path.dirname(ed.path) if ed is not None and ed.path else os.path.expanduser("~")
        paths, _ = QFileDialog.getOpenFileNames(self, _t("Open"), start, "All files (*);;Text (*.txt *.md *.log *.csv)")
        for p in paths:
            self.open_path(p)

    @staticmethod
    def read_text(path):
        with open(path, "rb") as f:
            raw = f.read()
        if b"\0" in raw[:8192] and not raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            raise ValueError("This looks like a binary file, not text.")
        for enc, bom in (("utf-8-sig", codecs.BOM_UTF8), ("utf-16", codecs.BOM_UTF16_LE), ("utf-16", codecs.BOM_UTF16_BE)):
            if raw.startswith(bom):
                return raw.decode(enc), enc, True
        try:
            return raw.decode("utf-8"), "utf-8", False
        except UnicodeDecodeError:
            return raw.decode("cp1252", errors="replace"), "cp1252", False

    def open_path(self, path):
        path = os.path.abspath(path)
        for ed in self.editors():
            if ed.path == path:
                self.tabs.setCurrentWidget(ed)
                return True
        if not os.path.exists(path):                    # "digonto-text newfile.txt": a new file with that name
            ed = self._target_editor()
            ed.path = path
            ed.set_language(lang_for(path))
            self.retitle(ed)
            return True
        if os.path.getsize(path) > 200 * 1024 * 1024:
            QMessageBox.warning(self, APP_NAME, "This file is too big for the text editor (over 200 MB).")
            return False
        try:
            text, enc, bom = self.read_text(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP_NAME, f"“{os.path.basename(path)}” could not be opened.\n\n{e}")
            return False
        ed = self._target_editor()
        ed.newline = "\r\n" if "\r\n" in text[:100000] else "\n"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        ed.setPlainText(text)
        ed.path, ed.encoding, ed.bom = path, enc, bom
        ed.set_language(lang_for(path))
        ed.document().setModified(False)
        ed.moveCursor(QTextCursor.Start)
        self.retitle(ed)
        if not os.access(path, os.W_OK):
            self.status_note(f"Read-only: you can't save over “{os.path.basename(path)}” - use Save as.")
        ui.add_recent(SLUG, path)
        return True

    def _target_editor(self):
        ed = self.ed()                  # reuse an empty, unchanged, unsaved tab
        if ed is not None and ed.path is None and not ed.document().isModified() and not ed.toPlainText():
            return ed
        return self.new_tab()

    def status_note(self, text):
        self.status.setText(text)
        QTimer.singleShot(6000, self.update_status)

    def save(self, as_new=False, ed=None):
        ed = ed or self.ed()
        if ed is None:
            return False
        path = ed.path
        if as_new or not path:
            start = path or os.path.join(os.path.expanduser("~"), "Untitled.txt")
            path, _ = QFileDialog.getSaveFileName(self, _t("Save as"), start, "All files (*)")
            if not path:
                return False
        text = ed.toPlainText()
        if ed.newline != "\n":
            text = text.replace("\n", ed.newline)
        enc = ed.encoding
        try:
            data = text.encode(enc, errors="strict")
        except UnicodeEncodeError:
            if QMessageBox.question(self, APP_NAME, f"Some characters can't be saved as {enc.upper()}.\n"
                                    "Save as UTF-8 instead?") != QMessageBox.Yes:
                return False
            enc = ed.encoding = "utf-8"
            data = text.encode(enc)
        try:
            tmp = path + ".digonto-tmp"
            with open(tmp, "wb") as f:              # write next to it first: a full disk can't destroy the file
                f.write(data)
            try:
                os.chmod(tmp, os.stat(path).st_mode)
            except OSError:
                pass
            os.replace(tmp, path)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            QMessageBox.warning(self, APP_NAME, f"Could not save “{os.path.basename(path)}”.\n\n{e.strerror or e}")
            return False
        if path != ed.path:
            ed.set_language(lang_for(path))
        ed.path = path
        ed.document().setModified(False)
        self.retitle(ed)
        ui.add_recent(SLUG, path)
        self.status_note(f"Saved {os.path.basename(path)}")
        return True

    def save_all(self):
        for ed in self.editors():
            if ed.document().isModified():
                self.save(ed=ed)

    def reload(self):
        ed = self.ed()
        if ed is None or not ed.path or not os.path.isfile(ed.path):
            return
        if ed.document().isModified() and QMessageBox.question(
                self, APP_NAME, "Throw away your changes and load the file again?") != QMessageBox.Yes:
            return
        text, enc, bom = self.read_text(ed.path)
        pos = ed.textCursor().position()
        ed.setPlainText(text.replace("\r\n", "\n").replace("\r", "\n"))
        ed.encoding, ed.bom = enc, bom
        ed.document().setModified(False)
        c = ed.textCursor()
        c.setPosition(min(pos, len(ed.toPlainText())))
        ed.setTextCursor(c)

    def set_encoding(self, name):
        ed = self.ed()
        if ed is not None:
            ed.encoding = {"UTF-8": "utf-8", "UTF-8 with BOM": "utf-8-sig", "UTF-16": "utf-16",
                           "Latin-1 (ISO-8859-1)": "latin-1", "Windows-1252": "cp1252"}[name]
            ed.document().setModified(True)
            self.update_status()

    def set_newline(self, nl):
        ed = self.ed()
        if ed is not None:
            ed.newline = nl
            ed.document().setModified(True)
            self.update_status()

    def print_it(self):
        ed = self.ed()
        if ed is None:
            return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        pr = QPrinter(QPrinter.HighResolution)
        pr.setDocName(ed.title().lstrip("* "))
        if QPrintDialog(pr, self).exec():
            doc = QTextDocument()
            doc.setPlainText(ed.toPlainText())
            f = QFont(ed.font())
            f.setPointSizeF(10)
            doc.setDefaultFont(f)
            doc.print_(pr)

    # ------------------------------------------------------------------ edit tools
    def goto_line(self):
        ed = self.ed()
        if ed is None:
            return
        n, ok = QInputDialog.getInt(self, _t("Go to line"), f"Line (1 – {ed.blockCount()}):",
                                    ed.textCursor().blockNumber() + 1, 1, ed.blockCount())
        if ok:
            c = QTextCursor(ed.document().findBlockByNumber(n - 1))
            ed.setTextCursor(c)
            ed.centerCursor()
            ed.setFocus()

    def _lines_selection(self, ed):
        c = ed.textCursor()
        a, z = c.selectionStart(), c.selectionEnd()
        doc = ed.document()
        b1, b2 = doc.findBlock(a), doc.findBlock(z if z == a or doc.findBlock(z).position() != z else z - 1)
        c.setPosition(b1.position())
        c.setPosition(b2.position() + b2.length() - 1, QTextCursor.KeepAnchor)
        return c

    def change_case(self, fn):
        ed = self.ed()
        if ed is None:
            return
        c = ed.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        t = c.selectedText()
        if t:
            a = c.selectionStart()
            c.insertText(fn(t).replace("\u2029", "\n"))
            c.setPosition(a)
            c.setPosition(a + len(t), QTextCursor.KeepAnchor)
            ed.setTextCursor(c)

    def sort_lines(self):
        ed = self.ed()
        if ed is None:
            return
        c = self._lines_selection(ed) if ed.textCursor().hasSelection() else None
        if c is None:
            c = ed.textCursor()
            c.select(QTextCursor.Document)
        lines = c.selectedText().split("\u2029")
        tail = []
        while lines and not lines[-1].strip():          # empty lines at the end stay at the end
            tail.append(lines.pop())
        c.insertText("\n".join(sorted(lines, key=str.lower) + tail))

    def duplicate_line(self):
        ed = self.ed()
        if ed is None:
            return
        c = self._lines_selection(ed)
        t = c.selectedText().replace("\u2029", "\n")
        c.clearSelection()
        c.insertText("\n" + t)

    def delete_line(self):
        ed = self.ed()
        if ed is None:
            return
        c = self._lines_selection(ed)
        c.beginEditBlock()
        c.removeSelectedText()
        if not c.atEnd():
            c.deleteChar()
        elif c.position() > 0:
            c.deletePreviousChar()
        c.endEditBlock()

    def toggle_comment(self):
        ed = self.ed()
        if ed is None:
            return
        mark = {"c": "//", "html": None, "xml": None, "markdown": None, "json": None}.get(getattr(ed, "lang", None), "#")
        if not mark:
            return
        c = self._lines_selection(ed)
        lines = c.selectedText().split("\u2029")
        on = all(ln.lstrip().startswith(mark) or not ln.strip() for ln in lines)
        out = []
        for ln in lines:
            if not ln.strip():
                out.append(ln)
            elif on:
                i = ln.index(mark)
                rest = ln[i + len(mark):]
                out.append(ln[:i] + (rest[1:] if rest.startswith(" ") else rest))
            else:
                ind = len(ln) - len(ln.lstrip())
                out.append(ln[:ind] + mark + " " + ln[ind:])
        c.insertText("\n".join(out))

    def trim_trailing(self):
        ed = self.ed()
        if ed is None:
            return
        c = ed.textCursor()
        c.beginEditBlock()
        b = ed.document().begin()
        while b.isValid():
            t = b.text()
            s = t.rstrip(" \t")
            if s != t:
                x = QTextCursor(b)
                x.setPosition(b.position() + len(s))
                x.setPosition(b.position() + len(t), QTextCursor.KeepAnchor)
                x.removeSelectedText()
            b = b.next()
        c.endEditBlock()

    # ------------------------------------------------------------------ view
    def set_wrap(self, on):
        self.wrap = on
        for ed in self.editors():
            ed.set_wrap(on)

    def set_numbers(self, on):
        self.show_numbers = on
        for ed in self.editors():
            ed.update_margin()
            ed.numbers.setVisible(on)
            cr = ed.contentsRect()
            ed.numbers.setGeometry(QRect(cr.left(), cr.top(), ed.number_width(), cr.height()))

    def set_whitespace(self, on):
        for ed in self.editors():
            o = ed.document().defaultTextOption()
            o.setFlags(o.flags() | QTextOption.ShowTabsAndSpaces if on else o.flags() & ~QTextOption.ShowTabsAndSpaces)
            ed.document().setDefaultTextOption(o)

    def zoom(self, d):
        self.font_size = 11.0 if d == 0 else max(6.0, min(48.0, self.font_size + d))
        for ed in self.editors():
            f = ed.font()
            f.setPointSizeF(self.font_size)
            ed.setFont(f)
            ed.setTabStopDistance(ed.fontMetrics().horizontalAdvance(" ") * 4)
            ed.update_margin()

    def about(self):
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<h3>{APP_NAME} {VERSION}</h3><p>A plain text editor: tabs, line numbers, find and "
                          "replace, go to line, word wrap and light colouring for code and config files. Keeps the "
                          "encoding and line endings of every file.</p><p>Part of the Digonto family of programs. "
                          "Nothing goes online.</p>")

    # ------------------------------------------------------------------ window
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile() and os.path.isfile(u.toLocalFile()):
                self.open_path(u.toLocalFile())

    def closeEvent(self, e):
        for ed in self.editors():
            if not self.maybe_save(ed):
                e.ignore()
                return
        e.accept()


def main():
    if "--version" in sys.argv:
        print(VERSION)
        return
    ui.mac_app_name(APP_NAME)
    app = QApplication(sys.argv)
    if ui.forward_to_running(SLUG, sys.argv[1:]):
        os._exit(0)
    ui.setup_app(app, APP_NAME, SLUG, ui.app_icon(HERE, SLUG))
    w = Main([a for a in sys.argv[1:] if not a.startswith("-")])
    w.show()

    def _open(p):
        w.open_path(p)
        w.raise_()
        w.activateWindow()
        return w
    ui.serve_single(SLUG, w, _open)
    rc = app.exec()
    os._exit(rc)


if __name__ == "__main__":
    main()
