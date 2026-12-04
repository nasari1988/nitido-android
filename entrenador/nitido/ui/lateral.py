"""Barra lateral: el proyecto abierto y los 5 pasos."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .comunes import transparente
from .estilo import GRIS, VERDE, VERDE_CLARO, con_clase, etiqueta, tarjeta

PASOS = [("Cargar pares", "antes → después"), ("Ampliar con aumentos", "giros y espejo"),
         ("Entrenar", "progreso y mejor vuelta"), ("Probar en fotos", "comparar antes/después"),
         ("Mandar al teléfono", "NPU del Poco F7")]


class BotonPaso(QPushButton):
    def __init__(self, n, titulo, sub):
        super().__init__()
        self.n = n
        self.setObjectName("paso")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"Paso {n}: {titulo}")
        fila = QHBoxLayout(self)
        fila.setContentsMargins(12, 8, 12, 8)
        fila.setSpacing(12)
        self.circulo = QLabel(str(n))
        self.circulo.setFixedSize(28, 28)
        self.circulo.setAlignment(Qt.AlignCenter)
        fila.addWidget(self.circulo)
        textos = QVBoxLayout()
        textos.setSpacing(0)
        self.titulo = etiqueta(titulo, "fuerte")
        textos.addWidget(self.titulo)
        textos.addWidget(etiqueta(sub, "lbl"))
        fila.addLayout(textos, 1)
        for w in (self.circulo, self.titulo):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        for i in range(textos.count()):
            textos.itemAt(i).widget().setAttribute(Qt.WA_TransparentForMouseEvents)
        self.marcar("pendiente")

    def marcar(self, estado):
        if estado == "hecho":
            self.circulo.setText("✓")
            self.circulo.setStyleSheet(f"background:{VERDE_CLARO};color:{VERDE};border-radius:14px;font-weight:700;")
        elif estado == "actual":
            self.circulo.setText(str(self.n))
            self.circulo.setStyleSheet(f"background:{VERDE};color:white;border-radius:14px;font-weight:700;")
        else:
            self.circulo.setText(str(self.n))
            self.circulo.setStyleSheet(f"border:2px solid #C9CED6;color:{GRIS};border-radius:14px;font-weight:600;")


class Lateral(QFrame):
    elegir_paso = Signal(int)
    cambiar_proyecto = Signal()
    abrir_ajustes = Signal()
    abrir_registro = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("lateral")
        self.setFixedWidth(270)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 20, 14, 16)
        v.setSpacing(6)

        card = tarjeta(sombra=False)
        c = QVBoxLayout(card)
        c.setContentsMargins(14, 14, 14, 14)
        c.setSpacing(8)
        c.addWidget(etiqueta("Proyecto", "lbl"))
        self.nombre = etiqueta("—", "fuerte", ajustar=True)
        c.addWidget(self.nombre)
        tag = etiqueta("Mi edición", "tag")
        c.addWidget(tag, 0, Qt.AlignLeft)
        b = QPushButton("Cambiar proyecto…")
        b.setMinimumHeight(36)
        b.clicked.connect(self.cambiar_proyecto.emit)
        c.addWidget(b)
        v.addWidget(card)
        v.addSpacing(10)
        v.addWidget(etiqueta("   Pasos", "lbl"))

        self.grupo = QButtonGroup(self)
        self.botones = []
        for i, (t, s) in enumerate(PASOS, start=1):
            bp = BotonPaso(i, t, s)
            self.grupo.addButton(bp, i)
            self.botones.append(bp)
            v.addWidget(bp)
        self.grupo.idClicked.connect(self.elegir_paso.emit)

        v.addStretch(1)
        for texto, senal in (("Ajustes", self.abrir_ajustes), ("Registro de la terminal", self.abrir_registro)):
            b = con_clase(QPushButton(texto), "plano")
            b.clicked.connect(senal.emit)
            v.addWidget(b)

    def poner_proyecto(self, p):
        self.nombre.setText(p.nombre if p else "Sin proyecto")

    def poner_paso(self, actual, hechos):
        for b in self.botones:
            b.setChecked(b.n == actual)
            b.marcar("actual" if b.n == actual else ("hecho" if b.n in hechos else "pendiente"))


__all__ = ["Lateral", "transparente"]
