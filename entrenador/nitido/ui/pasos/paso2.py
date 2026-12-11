"""Paso 2: cómo se preparan los pares (relleno a cuadrado y reducción sin deformar) y los aumentos.
La vista previa es real, con tu primera foto; el procesamiento de todos los pares llega en la Fase 3."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ... import fotos
from ..comunes import Imagen, caja_tarjeta, con_pie, encabezado, transparente
from ..estilo import GRIS, con_clase, etiqueta



class Paso2(QWidget):
    cambio = Signal()
    siguiente = Signal()

    def __init__(self):
        super().__init__()
        transparente(self)
        self.p = None
        self.indice = None
        self.lado = 1024
        self.base = None
        self.cargador = fotos.Cargador(self)
        self.cargador.lista.connect(self._foto_lista)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(18)
        cab, der = encabezado(2, "Ampliar pares con aumentos")
        self.tam = etiqueta("", "lbl")
        der.addWidget(self.tam)
        v.addWidget(cab)

        card, c = caja_tarjeta()
        fila = QHBoxLayout()
        fila.setSpacing(20)
        self.i_orig = Imagen("Tu primera foto", 240)
        self.i_cuad = Imagen("Rellenada a cuadrado", 240)
        self.i_red = Imagen("Reducida", 240)
        flecha = lambda: etiqueta('<span style="font-size:26px">→</span>', None)  # noqa: E731
        w, self.pie_orig = con_pie(self.i_orig, "1 · Original, tal cual")
        fila.addWidget(w, 3)
        fila.addWidget(flecha())
        w, self.pie_cuad = con_pie(self.i_cuad, "2 · Rellenada a cuadrado (sin recortar)")
        fila.addWidget(w, 2)
        fila.addWidget(flecha())
        w, self.pie_red = con_pie(self.i_red, "3 · Reducida, sin deformar")
        fila.addWidget(w, 2)
        c.addLayout(fila, 1)
        c.addWidget(etiqueta("El relleno (rayado) no cuenta al medir el parecido a tu edición: el modelo recibe un "
                             "mapa que le dice qué es foto y qué es relleno.", "lbl", ajustar=True))
        v.addWidget(card, 5)

        card, c = caja_tarjeta()
        self.rejilla = QGridLayout()
        self.rejilla.setSpacing(12)
        c.addLayout(self.rejilla)
        v.addWidget(card, 3)

        abajo = QHBoxLayout()
        abajo.setSpacing(16)
        card, c = caja_tarjeta((20, 16, 20, 16), 6)
        c.addWidget(etiqueta("Aumentos", "h2"))
        self.c_espejo = QCheckBox("Espejo horizontal")
        self.c_giros = QCheckBox("Giros de 90°")
        for cb in (self.c_espejo, self.c_giros):
            cb.toggled.connect(self._cambiar_aumentos)
            c.addWidget(cb)
        for texto, nota in (("Recortes", "Desactivado: nunca se recorta la foto."),
                            ("Cambios de color o brillo", "Desactivado: cambiaría justo lo que debe aprender.")):
            cb = QCheckBox(texto)
            cb.setEnabled(False)
            c.addWidget(cb)
            c.addWidget(etiqueta("      " + nota, "lbl"))
        c.addStretch(1)
        abajo.addWidget(card, 1)

        card, c = caja_tarjeta((20, 16, 20, 16), 10)
        c.addWidget(etiqueta("Resumen", "h2"))
        self.r1 = etiqueta("", None, ajustar=True)
        self.r2 = etiqueta("", None, ajustar=True)
        self.r3 = etiqueta("", None, ajustar=True)
        for r in (self.r1, self.r2, self.r3):
            c.addWidget(r)
        c.addWidget(etiqueta("Las fotos preparadas se guardarán una vez en el proyecto y se leerán por lotes del "
                             "disco; nunca se cargan todas en memoria.", "lbl", ajustar=True))
        c.addStretch(1)
        fila_b = QHBoxLayout()
        fila_b.addStretch(1)
        b = con_clase(QPushButton("Siguiente: entrenar"), "pri")
        b.clicked.connect(self.siguiente.emit)
        fila_b.addWidget(b)
        c.addLayout(fila_b)
        abajo.addWidget(card, 1)
        v.addLayout(abajo, 4)

    def set_proyecto(self, p, indice=None, primera=None):
        self.p = p
        self.indice = indice
        self.lado = int(p.entreno.get("lado", 768))
        self.tam.setText(f"Tamaño de trabajo: {self.lado}×{self.lado} (Entrenamiento › Ajustes avanzados)")
        self.pie_red.setText(f"3 · Reducida a {self.lado}×{self.lado}, sin deformar")
        for cb, k in ((self.c_espejo, "espejo"), (self.c_giros, "giros")):
            cb.blockSignals(True)
            cb.setChecked(bool(p.aumentos.get(k, True)))
            cb.blockSignals(False)
        transf = p.entreno.get("tipo", "color") in ("transformacion", "deformacion", "forma_color")
        self.c_giros.setEnabled(not transf)
        if transf:
            self.c_giros.blockSignals(True)
            self.c_giros.setChecked(False)
            self.c_giros.blockSignals(False)
        self.c_giros.setText("Giros de 90°" + ("   (desactivado en Transformación: pondría a las personas de lado)"
                                                if transf else ""))
        self.base = None
        if primera:
            self.i_orig.quitar("Cargando…")
            self.cargador.pedir("base", primera, 900)
        else:
            for i in (self.i_orig, self.i_cuad, self.i_red):
                i.quitar("Carga pares en el paso 1 para ver la vista previa")
        self._actualizar()

    def _foto_lista(self, _clave, img, tam):
        if img.isNull():
            self.i_orig.quitar("No se pudo abrir la foto")
            return
        self.base = img
        self.i_orig.poner(img)
        if tam and tam[0]:
            lado = max(tam)
            self.pie_orig.setText(f"1 · Original, tal cual ({tam[0]}×{tam[1]})")
            self.pie_cuad.setText(f"2 · Rellenada a {lado}×{lado} (sin recortar)")
        self.cuadrada = fotos.rellenar_cuadrado(img)
        self.i_cuad.poner(self.cuadrada)
        self.i_red.poner(self.cuadrada.scaled(self.lado // 4, self.lado // 4, Qt.KeepAspectRatio,
                                              Qt.SmoothTransformation))
        self._actualizar()

    def _cambiar_aumentos(self):
        self.p.aumentos = {"espejo": self.c_espejo.isChecked(), "giros": self.c_giros.isChecked()}
        self.cambio.emit()
        self._actualizar()

    def _actualizar(self):
        while self.rejilla.count():
            w = self.rejilla.takeAt(0).widget()
            if w:
                w.deleteLater()
        esp, gir = self.c_espejo.isChecked(), self.c_giros.isChecked()
        if self.base is not None:
            chica = self.cuadrada.scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            for col, (nombre, img) in enumerate(fotos.variantes(chica, esp, gir)):
                im = Imagen("", 90)
                im.poner(img)
                w, _ = con_pie(im, nombre)
                self.rejilla.addWidget(w, 0, col)
        else:
            self.rejilla.addWidget(QLabel(f'<span style="color:{GRIS}">Aquí verás las variantes de tu foto '
                                          f'(giros y espejo).</span>'), 0, 0)
        var = (2 if esp else 1) * (4 if gir else 1)
        buenos = [e for e in (self.indice or {}).get("pares", []) if e["estado"] != "apartado"]
        reserva = sum(1 for e in buenos if e.get("reservado"))
        entrenan = len(buenos) - reserva
        self.r1.setText(f"Cada foto: relleno a cuadrado → <b>{self.lado}×{self.lado}</b>")
        self.r2.setText(f"Por vuelta: <b>{entrenan} pares</b>, cada uno con una de sus {var} variantes al azar")
        self.r3.setText(f"Reservados para medir parecido: <b>{reserva} pares</b>")
