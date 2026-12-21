from PySide6.QtGui import QColor, QFont, QPalette

BG = "#0e1014"
PANEL = "#14171d"
CARD = "#1a1e26"
CARD_HOVER = "#20252f"
SELECT = "#243049"
BORDER = "#262c37"
TEXT = "#e7eaf0"
SUB = "#8a93a4"
DIM = "#5d6575"
ACCENT = "#5b8cff"
DANGER = "#ff5d6c"
LINK = "#7aa2ff"

MODALITY_COLORS = {
    "DX": "#5b8cff", "CR": "#5b8cff", "MG": "#5b8cff", "XA": "#5b8cff", "RF": "#5b8cff",
    "CT": "#33c3f0", "MR": "#9b7bff", "US": "#4fd1c5", "NM": "#f78fb3", "PT": "#f78fb3",
    "SEG": "#2ecc8f", "SR": "#ffb454", "KO": "#ffb454", "SC": "#d16cff", "OT": "#d16cff",
    "PR": "#ffd166", "DOC": "#ffb454",
}


def modality_color(mod):
    return QColor(MODALITY_COLORS.get((mod or "").upper(), "#8a93a4"))


def ui_font(size=9, weight=QFont.Normal):
    f = QFont("Segoe UI", size)
    f.setWeight(weight)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def apply(app):
    app.setStyle("Fusion")
    p = QPalette()
    p.setColor(QPalette.Window, QColor(BG))
    p.setColor(QPalette.WindowText, QColor(TEXT))
    p.setColor(QPalette.Base, QColor(PANEL))
    p.setColor(QPalette.AlternateBase, QColor(CARD))
    p.setColor(QPalette.Text, QColor(TEXT))
    p.setColor(QPalette.Button, QColor(CARD))
    p.setColor(QPalette.ButtonText, QColor(TEXT))
    p.setColor(QPalette.Highlight, QColor(SELECT))
    p.setColor(QPalette.HighlightedText, QColor(TEXT))
    p.setColor(QPalette.ToolTipBase, QColor(CARD))
    p.setColor(QPalette.ToolTipText, QColor(TEXT))
    p.setColor(QPalette.PlaceholderText, QColor(DIM))
    p.setColor(QPalette.Link, QColor(LINK))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(DIM))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(DIM))
    p.setColor(QPalette.Disabled, QPalette.WindowText, QColor(DIM))
    app.setPalette(p)
    app.setFont(ui_font(9))
    app.setStyleSheet(STYLESHEET)


STYLESHEET = f"""
QMainWindow, QWidget#Central {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QToolTip {{ background: {CARD}; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px 8px; border-radius: 6px; }}
QSplitter::handle {{ background: {BG}; }}
QSplitter::handle:horizontal {{ width: 6px; }}
QSplitter::handle:vertical {{ height: 6px; }}
QFrame#Panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QLabel#PanelTitle {{ color: {SUB}; font-size: 8pt; font-weight: 600; letter-spacing: 1px; padding: 2px 2px; }}
QLabel#InfoTitle {{ font-size: 12pt; font-weight: 600; }}
QLabel#InfoSub {{ color: {SUB}; }}
QLabel#Key {{ color: {SUB}; }}
QLabel#Val {{ color: {TEXT}; }}
QTreeView, QListView, QTextBrowser {{
    background: transparent; border: none; outline: 0;
    selection-background-color: {SELECT};
}}
QTreeView#Tags {{ font-family: 'Segoe UI'; }}
QTreeView#Tags::item {{ padding: 2px 0px; border: none; }}
QTreeView#Tags::item:hover {{ background: {CARD_HOVER}; }}
QTreeView#Tags::item:selected {{ background: {SELECT}; color: {TEXT}; }}
QHeaderView::section {{
    background: {PANEL}; color: {SUB}; border: none; border-bottom: 1px solid {BORDER};
    padding: 5px 6px; font-weight: 600;
}}
QLineEdit {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 10px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus {{ border: 1px solid {ACCENT}; }}
QPushButton, QToolButton {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 12px;
}}
QPushButton:hover, QToolButton:hover {{ background: {CARD_HOVER}; border-color: #333b49; }}
QPushButton:pressed, QToolButton:pressed {{ background: {SELECT}; }}
QToolButton:checked {{ background: {SELECT}; border-color: {ACCENT}; color: #ffffff; }}
QPushButton:disabled, QToolButton:disabled {{ color: {DIM}; background: {PANEL}; }}
QPushButton#Danger {{ color: {DANGER}; }}
QPushButton#Danger:hover {{ background: #3a1d24; border-color: {DANGER}; }}
QPushButton#Primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: #6d99ff; }}
QToolBar {{ background: {BG}; border: none; spacing: 6px; padding: 6px 8px; }}
QToolBar::separator {{ background: {BORDER}; width: 1px; margin: 6px 6px; }}
QComboBox {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 7px; padding: 5px 10px; min-width: 120px;
}}
QComboBox:hover {{ border-color: #333b49; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {BORDER}; selection-background-color: {SELECT}; outline: 0; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #ffffff; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: #dfe7ff; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2c3340; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #3a4353; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2c3340; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {BG}; color: {SUB}; }}
QStatusBar::item {{ border: none; }}
QProgressBar {{ background: {CARD}; border: none; border-radius: 3px; max-height: 6px; min-width: 140px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QMenu {{ background: {CARD}; border: 1px solid {BORDER}; padding: 4px; border-radius: 8px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {SELECT}; }}
QTreeView {{ show-decoration-selected: 0; }}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border-radius: 4px; border: 1px solid #3a4353; background: {CARD}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QCheckBox::indicator:disabled {{ background: {PANEL}; border-color: {BORDER}; }}
QMessageBox {{ background: {PANEL}; }}
QDialog {{ background: {PANEL}; }}
"""
