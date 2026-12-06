"""Piezas que se repiten en los pasos."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from .estilo import GRIS, con_clase, etiqueta, tarjeta

FASE3 = "Llega en la Fase 3 (entrenamiento)"
FASE4 = "Llega en la Fase 4 (conversión para la NPU)"
FASE5 = "Llega en la Fase 5 (envío por Wi-Fi)"


def transparente(w):
    w.setObjectName("transparente")
    return w


def encabezado(paso, titulo):
    """Fila de título del paso; devuelve (widget, layout de la derecha)."""
    w = transparente(QWidget())
    fila = QHBoxLayout(w)
    fila.setContentsMargins(0, 0, 0, 0)
    fila.setSpacing(12)
    textos = QVBoxLayout()
    textos.setSpacing(2)
    textos.addWidget(etiqueta(f"Paso {paso} de 5", "lbl"))
    w.titulo = etiqueta(titulo, "h1")
    textos.addWidget(w.titulo)
    fila.addLayout(textos)
    fila.addStretch(1)
    derecha = QHBoxLayout()
    derecha.setSpacing(12)
    fila.addLayout(derecha)
    return w, derecha


class Imagen(QLabel):
    """Muestra una foto ajustada a su espacio sin deformarla; sin foto, un texto gris."""

    def __init__(self, texto="", alto_min=120):
        super().__init__(texto)
        self.setObjectName("imagen")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(alto_min)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setWordWrap(True)
        self._texto = texto
        self._img = None

    def poner(self, qimage):
        self._img = qimage if qimage is not None and not qimage.isNull() else None
        self._repintar()

    def quitar(self, texto=None):
        self._img = None
        if texto is not None:
            self._texto = texto
        self._repintar()

    def _repintar(self):
        if self._img is None:
            self.setPixmap(QPixmap())
            self.setText(self._texto)
            return
        pm = QPixmap.fromImage(self._img).scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(pm)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._img is not None:
            self._repintar()


def con_pie(widget, texto):
    """Un widget con una línea gris debajo; devuelve (contenedor, etiqueta del pie)."""
    c = transparente(QWidget())
    v = QVBoxLayout(c)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(6)
    v.addWidget(widget, 1)
    pie = etiqueta(texto, "lbl")
    v.addWidget(pie)
    return c, pie


class Segmentado(QFrame):
    cambio = Signal(int)

    def __init__(self, opciones, elegido=0):
        super().__init__()
        self.setObjectName("seg")
        fila = QHBoxLayout(self)
        fila.setContentsMargins(4, 4, 4, 4)
        fila.setSpacing(4)
        self.grupo = QButtonGroup(self)
        for i, o in enumerate(opciones):
            b = con_clase(QPushButton(o), "seg")
            b.setCheckable(True)
            b.setChecked(i == elegido)
            self.grupo.addButton(b, i)
            fila.addWidget(b)
        self.grupo.idClicked.connect(self.cambio.emit)


def caja_tarjeta(margen=(16, 16, 16, 16), espacio=12, horizontal=False):
    t = tarjeta()
    lay = (QHBoxLayout if horizontal else QVBoxLayout)(t)
    lay.setContentsMargins(*margen)
    lay.setSpacing(espacio)
    return t, lay


def fila_estado(simbolo, color, titulo, detalle, apagado=False):
    """Una fila de lista con símbolo, título y detalle (pasos de conversión, revisiones)."""
    w = transparente(QWidget())
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 8, 0, 8)
    ico = QLabel(f'<span style="color:{color};font-size:17px;font-weight:700">{simbolo}</span>')
    ico.setFixedWidth(26)
    ico.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
    h.addWidget(ico)
    v = QVBoxLayout()
    v.setSpacing(2)
    t = etiqueta(titulo, "fuerte")
    if apagado:
        t.setStyleSheet(f"color:{GRIS};")
    v.addWidget(t)
    v.addWidget(etiqueta(detalle, "lbl", ajustar=True))
    h.addLayout(v, 1)
    return w


# ---------- avisos propios ----------
# Los QMessageBox de Qt no se agrandan bien en COSMIC/Wayland y cortaban el texto; esta ventana
# se ajusta a su contenido, con un ancho fijo y el texto en varias líneas.
def _cuadro(padre, titulo, html, tipo, botones):
    from html import escape

    from .estilo import NARANJA, VERDE, con_clase
    d = QDialog(padre)
    d.setWindowTitle(titulo)
    d.setMinimumWidth(560)
    v = QVBoxLayout(d)
    v.setContentsMargins(24, 20, 24, 18)
    v.setSpacing(16)
    fila = QHBoxLayout()
    fila.setSpacing(14)
    color, simbolo = (NARANJA, "!") if tipo == "aviso" else (VERDE, "i")
    ico = QLabel(f'<span style="color:{color};font-size:22px;font-weight:700">{simbolo}</span>')
    ico.setFixedWidth(26)
    ico.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
    fila.addWidget(ico)
    texto = QLabel(html if "<" in html else escape(html).replace("\n", "<br>"))
    texto.setWordWrap(True)
    texto.setTextFormat(Qt.RichText)
    texto.setTextInteractionFlags(Qt.TextSelectableByMouse)
    texto.setMinimumWidth(480)
    fila.addWidget(texto, 1)
    v.addLayout(fila)
    abajo = QHBoxLayout()
    abajo.addStretch(1)
    resultado = {"si": False}
    for i, (t, si) in enumerate(botones):
        b = QPushButton(t)
        if i == len(botones) - 1:
            con_clase(b, "pri")
            b.setDefault(True)
        b.clicked.connect(lambda _=False, si=si: (resultado.__setitem__("si", si), d.accept()))
        abajo.addWidget(b)
    v.addLayout(abajo)
    d.adjustSize()
    d.exec()
    return resultado["si"]


def mensaje(padre, titulo, html):
    _cuadro(padre, titulo, html, "info", [("Aceptar", True)])


def aviso(padre, titulo, html):
    _cuadro(padre, titulo, html, "aviso", [("Aceptar", True)])


def pregunta(padre, titulo, html, si="Sí", no="No"):
    """True si eligió «si»."""
    return _cuadro(padre, titulo, html, "aviso", [(no, False), (si, True)])
