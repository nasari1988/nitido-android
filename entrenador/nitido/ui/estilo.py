"""Estilo claro tipo vidrio (glass): fondo suave pintado dentro de la ventana y paneles blancos
semitransparentes encima. El fondo es un degradado liso, así que no hace falta desenfocarlo."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QRadialGradient
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QLabel, QWidget

VERDE = "#0B7A67"
VERDE_CLARO = "#E3F4F0"
NARANJA = "#B45F06"
ROJO = "#C2352B"
AZUL = "#1F55B0"
GRIS = "#5F6775"
TEXTO = "#1B1F27"

QSS = f"""
QWidget {{ color: {TEXTO}; font-size: 15px; }}
#transparente {{ background: transparent; }}
QMenuBar {{ background: rgba(255,255,255,120); border-bottom: 1px solid rgba(255,255,255,210); padding: 2px 8px; font-size: 14px; }}
QMenuBar::item {{ padding: 6px 12px; border-radius: 6px; background: transparent; }}
QMenuBar::item:selected {{ background: rgba(255,255,255,220); }}
QMenu {{ background: #FFFFFF; border: 1px solid #C9CED6; padding: 6px; font-size: 14px; }}
QMenu::item {{ padding: 8px 32px 8px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {VERDE_CLARO}; color: {TEXTO}; }}
QMenu::item:disabled {{ color: #9AA1AD; }}
QMenu::separator {{ height: 1px; background: #E1E4E9; margin: 4px 8px; }}
QStatusBar {{ background: rgba(255,255,255,120); border-top: 1px solid rgba(255,255,255,210); }}
QStatusBar QLabel {{ color: {GRIS}; font-size: 13px; padding: 0 8px; }}
QFrame#lateral {{ background: rgba(255,255,255,95); border-right: 1px solid rgba(255,255,255,210); }}
QFrame#monitor {{ background: rgba(255,255,255,95); border-left: 1px solid rgba(255,255,255,210); }}
QFrame#tarjeta {{ background: rgba(255,255,255,150); border: 1px solid rgba(255,255,255,220); border-radius: 18px; }}
QFrame#aviso {{ background: rgba(255,240,214,200); border: 1px solid {NARANJA}; border-radius: 12px; }}
QFrame#seg {{ background: rgba(255,255,255,140); border: 1px solid rgba(255,255,255,220); border-radius: 12px; }}
QLabel[clase="lbl"] {{ color: {GRIS}; font-size: 13px; }}
QLabel[clase="h1"] {{ font-size: 28px; font-weight: 700; }}
QLabel[clase="h2"] {{ font-size: 17px; font-weight: 700; }}
QLabel[clase="fuerte"] {{ font-weight: 600; }}
QLabel[clase="valor"] {{ font-size: 22px; font-weight: 700; }}
QLabel[clase="tag"] {{ background: {VERDE_CLARO}; color: {VERDE}; border-radius: 10px; padding: 2px 10px;
  font-size: 12px; font-weight: 600; }}
QLabel#imagen {{ background: rgba(205,212,224,140); border-radius: 12px; color: {GRIS}; font-size: 14px; }}
QPushButton {{ background: rgba(255,255,255,185); border: 1px solid rgba(20,30,50,32); border-radius: 12px;
  padding: 0 18px; min-height: 44px; font-weight: 600; }}
QPushButton:hover {{ background: rgba(255,255,255,235); }}
QPushButton:disabled {{ color: rgba(27,31,39,100); background: rgba(255,255,255,110); }}
QPushButton[clase="pri"] {{ background: {VERDE}; color: white; border-color: {VERDE}; }}
QPushButton[clase="pri"]:disabled {{ background: rgba(11,122,103,90); color: rgba(255,255,255,210); }}
QPushButton[clase="peligro"] {{ color: {ROJO}; border-color: {ROJO}; }}
QPushButton[clase="peligro"]:disabled {{ color: rgba(194,53,43,110); border-color: rgba(194,53,43,90); }}
QPushButton[clase="seg"] {{ background: transparent; border: 0; min-height: 36px; border-radius: 9px; padding: 0 14px; }}
QPushButton[clase="seg"]:checked {{ background: {VERDE}; color: white; }}
QPushButton#paso {{ background: transparent; border: 0; border-radius: 10px; padding: 0; min-height: 60px; text-align: left; }}
QPushButton#paso:hover {{ background: rgba(255,255,255,170); }}
QPushButton#paso:checked {{ background: {VERDE_CLARO}; }}
QPushButton[clase="plano"] {{ background: transparent; border: 0; text-align: left; padding: 0 12px; font-weight: 500; }}
QPushButton[clase="plano"]:hover {{ background: rgba(255,255,255,170); }}
QProgressBar {{ background: #E1E4E9; border: 0; border-radius: 4px; max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {VERDE}; border-radius: 4px; }}
QPlainTextEdit {{ background: rgba(255,255,255,170); border: 1px solid rgba(20,30,50,28); border-radius: 10px;
  font-family: monospace; font-size: 12px; }}
QListWidget#tira {{ background: transparent; border: 0; outline: 0; }}
QListWidget#tira::item {{ background: rgba(255,255,255,150); border: 1px solid rgba(255,255,255,220);
  border-radius: 10px; padding: 6px; color: {TEXTO}; }}
QListWidget#tira::item:selected {{ background: rgba(255,255,255,215); border: 2px solid {VERDE}; color: {TEXTO}; }}
QCheckBox {{ spacing: 10px; min-height: 32px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; }}
QSlider::groove:horizontal {{ height: 6px; background: #D5DAE1; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {VERDE}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: white; border: 1px solid #C9CED6; width: 20px; margin: -8px 0; border-radius: 10px; }}
QScrollArea {{ background: transparent; border: 0; }}
QToolTip {{ background: white; color: {TEXTO}; border: 1px solid #C9CED6; padding: 6px; }}
"""

MANCHAS = [((0.08, -0.05), 0.75, "#C9E4F8"), ((0.98, 0.15), 0.65, "#E4D9F8"), ((0.55, 1.12), 0.7, "#CFEFE3")]


def aplicar(app):
    f = QFont()
    f.setFamilies(["Inter", "Fira Sans", "Ubuntu", "Noto Sans", "DejaVu Sans"])
    f.setPointSizeF(11)
    app.setFont(f)
    app.setStyleSheet(QSS)


def pintar_fondo(widget):
    """Gris azulado claro con manchas suaves azul, lila y menta."""
    p = QPainter(widget)
    p.fillRect(widget.rect(), QColor("#EEF1F6"))
    w, h = widget.width(), widget.height()
    for (fx, fy), radio, color in MANCHAS:
        g = QRadialGradient(QPointF(fx * w, fy * h), radio * max(w, h))
        c = QColor(color)
        g.setColorAt(0, c)
        c.setAlpha(0)
        g.setColorAt(1, c)
        p.fillRect(widget.rect(), g)
    p.end()


class Fondo(QWidget):
    def paintEvent(self, _):
        pintar_fondo(self)


def tarjeta(sombra=True):
    t = QFrame()
    t.setObjectName("tarjeta")
    if sombra:
        s = QGraphicsDropShadowEffect(t)
        s.setBlurRadius(36)
        s.setOffset(0, 8)
        s.setColor(QColor(30, 45, 80, 24))
        t.setGraphicsEffect(s)
    return t


def etiqueta(texto, clase=None, ajustar=False, seleccionable=False):
    l = QLabel(texto)
    if clase:
        l.setProperty("clase", clase)
    l.setWordWrap(ajustar)
    if seleccionable:
        l.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return l


def con_clase(widget, clase):
    widget.setProperty("clase", clase)
    return widget
