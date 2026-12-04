"""Estilo claro tipo vidrio (glass): fondo suave pintado dentro de la ventana y paneles blancos
semitransparentes encima. El fondo es un degradado liso, así que no hace falta desenfocarlo."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QRadialGradient
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QLabel, QWidget

VERDE = "#0B7A67"
NARANJA = "#B45F06"
ROJO = "#C2352B"
GRIS = "#5F6775"
TEXTO = "#1B1F27"

QSS = f"""
QWidget {{ color: {TEXTO}; font-size: 15px; }}
QFrame#tarjeta {{ background: rgba(255,255,255,150); border: 1px solid rgba(255,255,255,220); border-radius: 18px; }}
QFrame#aviso {{ background: rgba(255,240,214,200); border: 1px solid {NARANJA}; border-radius: 12px; }}
#transparente {{ background: transparent; }}
QLabel[clase="lbl"] {{ color: {GRIS}; font-size: 13px; }}
QLabel[clase="h1"] {{ font-size: 28px; font-weight: 700; }}
QLabel[clase="fuerte"] {{ font-weight: 600; }}
QPushButton {{ background: rgba(255,255,255,185); border: 1px solid rgba(20,30,50,32); border-radius: 12px;
  padding: 0 18px; min-height: 44px; font-weight: 600; }}
QPushButton:hover {{ background: rgba(255,255,255,235); }}
QPushButton:disabled {{ color: rgba(27,31,39,110); }}
QPushButton[clase="pri"] {{ background: {VERDE}; color: white; border-color: {VERDE}; }}
QPushButton[clase="pri"]:disabled {{ background: rgba(11,122,103,90); color: rgba(255,255,255,210); }}
QProgressBar {{ background: #E1E4E9; border: 0; border-radius: 4px; max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {VERDE}; border-radius: 4px; }}
QPlainTextEdit {{ background: rgba(255,255,255,170); border: 1px solid rgba(20,30,50,28); border-radius: 10px;
  font-family: monospace; font-size: 12px; }}
"""


def aplicar(app):
    f = QFont()
    f.setFamilies(["Inter", "Fira Sans", "Ubuntu", "Noto Sans", "DejaVu Sans"])
    f.setPointSizeF(11)
    app.setFont(f)
    app.setStyleSheet(QSS)


class Fondo(QWidget):
    """Base de las ventanas: gris azulado claro con manchas suaves azul, lila y menta."""

    MANCHAS = [((0.08, -0.05), 0.75, "#C9E4F8"), ((0.98, 0.15), 0.65, "#E4D9F8"), ((0.55, 1.12), 0.7, "#CFEFE3")]

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#EEF1F6"))
        w, h = self.width(), self.height()
        for (fx, fy), radio, color in self.MANCHAS:
            g = QRadialGradient(QPointF(fx * w, fy * h), radio * max(w, h))
            c = QColor(color)
            g.setColorAt(0, c)
            c.setAlpha(0)
            g.setColorAt(1, c)
            p.fillRect(self.rect(), g)
        p.end()


def tarjeta():
    t = QFrame()
    t.setObjectName("tarjeta")
    sombra = QGraphicsDropShadowEffect(t)
    sombra.setBlurRadius(40)
    sombra.setOffset(0, 10)
    sombra.setColor(QColor(30, 45, 80, 28))
    t.setGraphicsEffect(sombra)
    return t


def etiqueta(texto, clase=None, ajustar=False):
    l = QLabel(texto)
    if clase:
        l.setProperty("clase", clase)
    l.setWordWrap(ajustar)
    l.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return l


def boton_principal(b):
    b.setProperty("clase", "pri")
    return b
