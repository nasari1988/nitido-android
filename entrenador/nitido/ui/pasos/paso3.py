"""Paso 3: entrenar. El entrenamiento corre en otro proceso; aquí solo se manda y se muestra:
progreso, gráfica de «parecido a mi edición», ejemplos por vuelta y la mejor vuelta guardada."""
import json
import multiprocessing as mp
import queue

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QListWidget, QPlainTextEdit, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from ... import rutas
from ...registro import log
from ..comunes import aviso, pregunta, Imagen, caja_tarjeta, con_pie, encabezado, transparente
from ..estilo import GRIS, NARANJA, VERDE, con_clase, etiqueta


def _tiempo(s):
    s = int(s)
    return f"{s // 3600} h {s % 3600 // 60:02d} min" if s >= 3600 else f"{s // 60} min" if s >= 60 else f"{s} s"


class Grafica(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.valores, self.vueltas = [], 80

    def poner(self, valores, vueltas):
        self.valores, self.vueltas = list(valores), max(vueltas, len(valores), 2)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        izq, der, arr, aba = 48, 14, 12, 26
        w, h = self.width() - izq - der, self.height() - arr - aba
        bajo = min(0.0, min(self.valores, default=0))
        alto = 100.0

        def Y(v):
            return arr + (alto - v) / (alto - bajo) * h

        def X(i):
            return izq + i * w / max(1, self.vueltas - 1)

        p.setPen(QPen(QColor("#E1E4E9"), 1))
        f = p.font()
        f.setPointSizeF(8.5)
        p.setFont(f)
        for v in (0, 25, 50, 75, 100):
            p.setPen(QPen(QColor("#E1E4E9"), 1))
            p.drawLine(izq, int(Y(v)), izq + w, int(Y(v)))
            p.setPen(QColor(GRIS))
            p.drawText(0, int(Y(v)) - 7, izq - 8, 14, Qt.AlignRight | Qt.AlignVCenter, f"{v} %")
        for i in sorted({0, self.vueltas // 4, self.vueltas // 2, 3 * self.vueltas // 4, self.vueltas - 1}):
            p.drawText(int(X(i)) - 20, arr + h + 6, 40, 16, Qt.AlignHCenter, str(i + 1))
        if not self.valores:
            p.drawText(self.rect(), Qt.AlignCenter, "La gráfica aparece al terminar la primera vuelta")
            return
        p.setPen(QPen(QColor(VERDE), 2.5))
        pts = [QPointF(X(i), Y(v)) for i, v in enumerate(self.valores)]
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a, b)
        if len(pts) == 1:
            p.drawEllipse(pts[0], 2, 2)
        i = max(range(len(self.valores)), key=lambda k: self.valores[k])
        p.setPen(QPen(QColor(NARANJA), 3))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(pts[i], 6, 6)
        p.drawText(pts[i] + QPointF(10, -10), f"Mejor: vuelta {i + 1} ({self.valores[i]:.1f} %)")


class Paso3(QWidget):
    cambio = Signal()
    siguiente = Signal()
    estado_cambio = Signal(str)   # "entrenando" | "pausado" | "parado"
    modelo_nuevo = Signal()

    def __init__(self):
        super().__init__()
        transparente(self)
        self.p = None
        self.proc = None
        self.estado = "parado"
        self.indice_listo = False
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(18)
        cab, der = encabezado(3, "Entrenar «Mi edición»")
        self.titulo = cab.titulo
        self.b_iniciar = con_clase(QPushButton("Iniciar"), "pri")
        self.b_pausar = QPushButton("Pausar")
        self.b_reanudar = QPushButton("Reanudar")
        self.b_detener = con_clase(QPushButton("Detener"), "peligro")
        self.b_iniciar.clicked.connect(lambda: self.iniciar(False))
        self.b_pausar.clicked.connect(self.pausar)
        self.b_reanudar.clicked.connect(self.reanudar)
        self.b_detener.clicked.connect(self.detener)
        for b in (self.b_iniciar, self.b_pausar, self.b_reanudar, self.b_detener):
            der.addWidget(b)
        v.addWidget(cab)

        card, c = caja_tarjeta()
        arriba = QHBoxLayout()
        self.t_ejemplos = etiqueta("Ejemplos por vuelta", "h2")
        arriba.addWidget(self.t_ejemplos)
        arriba.addWidget(etiqueta("la misma foto de prueba (un par reservado) en cada vuelta", "lbl"))
        arriba.addStretch(1)
        c.addLayout(arriba)
        fila = QGridLayout()
        fila.setSpacing(12)
        self.ej = []
        for col, (texto, pie) in enumerate((("Antes", "Antes (original)"), ("Mi edición", "Mi edición (objetivo)"),
                                            ("Resultado del modelo", "Modelo"))):
            im = Imagen(texto, 200)
            w, pie_w = con_pie(im, pie)
            self.ej.append((im, pie_w))
            fila.addWidget(w, 0, col)
        c.addLayout(fila, 1)
        v.addWidget(card, 5)

        card, c = caja_tarjeta((20, 14, 20, 14), 8)
        fila = QHBoxLayout()
        self.t_vuelta = etiqueta("Aún no se ha entrenado", "h2")
        fila.addWidget(self.t_vuelta)
        self.t_detalle = etiqueta("", "lbl")
        fila.addWidget(self.t_detalle)
        fila.addStretch(1)
        self.t_eta = etiqueta("", None)
        fila.addWidget(self.t_eta)
        c.addLayout(fila)
        self.barra = QProgressBar()
        self.barra.setTextVisible(False)
        c.addWidget(self.barra)
        v.addWidget(card)

        abajo = QHBoxLayout()
        abajo.setSpacing(16)
        card, c = caja_tarjeta((20, 16, 20, 16), 8)
        t = QHBoxLayout()
        t.addWidget(etiqueta("Parecido a mi edición", "h2"))
        t.addWidget(etiqueta("cuánto de tu edición reproduce en pares que no vio · 0 % = no cambia nada, "
                             "100 % = igual a ti", "lbl"))
        t.addStretch(1)
        c.addLayout(t)
        self.grafica = Grafica()
        c.addWidget(self.grafica, 1)
        abajo.addWidget(card, 3)
        card, c = caja_tarjeta((20, 16, 20, 16), 8)
        c.addWidget(etiqueta("Vueltas guardadas", "h2"))
        self.vueltas = QListWidget()
        self.vueltas.setObjectName("tira")
        self.vueltas.setMaximumHeight(80)
        c.addWidget(self.vueltas)
        c.addWidget(etiqueta("Registro", "h2"))
        self.reg = QPlainTextEdit()
        self.reg.setReadOnly(True)
        self.reg.setMaximumBlockCount(2000)
        self.reg.setPlaceholderText("Aquí saldrá lo que va pasando en el entrenamiento.")
        c.addWidget(self.reg, 1)
        abajo.addWidget(card, 2)
        v.addLayout(abajo, 4)

        self.reloj = QTimer(self)
        self.reloj.timeout.connect(self._leer)
        self._botones()

    # ---------- proyecto ----------
    def set_proyecto(self, p):
        self.p = p
        tipo = p.entreno.get("tipo", "color")
        self.titulo.setText("Entrenar «Mi edición» · " + {"transformacion": "transformación", "deformacion": "🌀 deformación",
                                                      "forma_color": "🌀 forma y luego color"}
                            .get(tipo, "tono y color"))
        self._cargar_historial()
        self._botones()
        self.mostrar_estimado()

    def poner_indice(self, idx):
        buenos = [e for e in (idx or {}).get("pares", []) if e["estado"] != "apartado"]
        self.indice_listo = bool(buenos)
        self.n_entreno = sum(1 for e in buenos if not e.get("reservado")) or len(buenos)
        self._botones()
        self.mostrar_estimado()

    def estimado_s(self):
        """Segundos estimados para todo el entrenamiento, con lo que midió la autoprueba en tu tarjeta."""
        if not getattr(self, "n_entreno", 0) or not self.p:
            return None
        cfg = rutas.leer_config()
        med = cfg.get("rendimiento") or {}
        if cfg.get("usar_cpu") or not med:
            return None
        lado = int(self.p.entreno.get("lado", 768))
        tipo = self.p.entreno.get("tipo", "color")
        # medidas de la autoprueba: «512» (tono y color) o «pix2pix:512» (transformación); las viejas
        # «transformacion:512» eran de la red anterior y ya no sirven
        pref = ("resnet34:" if self.p.entreno.get("partida") == "existente" else "pix2pix:") \
            if tipo in ("transformacion", "deformacion", "forma_color") else ""
        med = {k[len(pref):]: v for k, v in med.items() if (k.startswith(pref) if pref else ":" not in k)}
        if not med:
            return None
        if str(lado) in med:
            s = med[str(lado)]["s_ejemplo"]
        else:  # escala por área desde la medida más cercana
            cerca = min(med, key=lambda k: abs(int(k) - lado))
            s = med[cerca]["s_ejemplo"] * (lado / int(cerca)) ** 2
        vueltas = int(self.p.entreno.get("vueltas", 80))
        return self.n_entreno * vueltas * s * 1.15  # +15 %: medir parecido y guardar cada vuelta

    def mostrar_estimado(self):
        if self.estado != "parado":
            return
        t = self.estimado_s()
        if t is None:
            self.t_eta.setText("Tiempo estimado: corre la autoprueba para medir tu tarjeta"
                               if getattr(self, "n_entreno", 0) else "")
        else:
            lado = self.p.entreno.get("lado", 768)
            self.t_eta.setText(f"Tiempo estimado: ≈ {_tiempo(t)} ({self.n_entreno} pares × "
                               f"{self.p.entreno.get('vueltas', 80)} vueltas a {lado}×{lado})")

    def _cargar_historial(self):
        hist = []
        try:
            hist = json.loads((self.p.ruta / "modelo" / "historial.json").read_text())["parecido"]
        except (OSError, ValueError, KeyError):
            pass
        self.grafica.poner(hist, int(self.p.entreno.get("vueltas", 80)))
        self.vueltas.clear()
        if hist:
            i = max(range(len(hist)), key=lambda k: hist[k])
            self.vueltas.addItem(f"Vuelta {i + 1} · {hist[i]:.1f} %  — mejor")
            self.vueltas.addItem(f"Vuelta {len(hist)} · {hist[-1]:.1f} %  — última (para reanudar)")
            self.t_vuelta.setText(f"Vuelta {len(hist)} de {self.p.entreno.get('vueltas', 80)}")
        else:
            self.t_vuelta.setText("Aún no se ha entrenado")
        self.barra.setValue(0)

    def _botones(self):
        hay_ultima = bool(self.p) and (self.p.ruta / "modelo" / "ultima.pt").exists()
        self.b_iniciar.setEnabled(self.estado == "parado" and self.indice_listo)
        self.b_iniciar.setToolTip("" if self.indice_listo else "Primero carga y prepara pares en el paso 1")
        self.b_pausar.setEnabled(self.estado == "entrenando")
        self.b_reanudar.setEnabled(self.estado == "pausado" or (self.estado == "parado" and hay_ultima
                                                                 and self.indice_listo))
        self.b_detener.setEnabled(self.estado in ("entrenando", "pausado"))

    def _poner_estado(self, e):
        self.estado = e
        self._botones()
        self.estado_cambio.emit(e)

    # ---------- órdenes ----------
    def iniciar(self, reanudar=False, ajustes_extra=None):
        if self.proc is not None:
            return
        if not reanudar and (self.p.ruta / "modelo" / "ultima.pt").exists():
            r = pregunta(self, "Empezar de cero",
                                     "Ya hay un entrenamiento guardado. ¿Empezar de cero? "
                                     "(Para seguir donde se quedó, usa «Reanudar».)")
            if not r:
                return
        cfg = rutas.leer_config()
        aj = dict(self.p.entreno, espejo=self.p.aumentos.get("espejo", True), giros=self.p.aumentos.get("giros", True),
                  usar_cpu=bool(cfg.get("usar_cpu")))
        aj.update(ajustes_extra or {})
        self.antes_de_entrenar()  # la ventana suelta la memoria de la tarjeta que tenga (prueba, autoprueba)
        from ... import instalar
        instalar.soltar_memoria_tarjeta()
        ctx = mp.get_context("spawn")
        self.q, self.ordenes = ctx.Queue(), ctx.Queue()
        from ... import entrenar
        self.proc = ctx.Process(target=entrenar.proceso, args=(str(self.p.ruta), aj, self.q, self.ordenes, reanudar),
                                daemon=False)
        self.proc.start()
        self.reloj.start(200)
        if not reanudar:
            self.grafica.poner([], int(aj["vueltas"]))
            self.vueltas.clear()
            self.t_vuelta.setText(f"Vuelta 0 de {aj['vueltas']} · preparando…")
        self._log(("reanudando" if reanudar else "iniciando") + f" entrenamiento ({aj['lado']}×{aj['lado']}, "
                  f"{aj['vueltas']} vueltas)")
        self._poner_estado("entrenando")

    antes_de_entrenar = staticmethod(lambda: None)  # la ventana lo conecta (suelta el modelo del paso 4)

    def pausar(self):
        if self.proc is not None and self.estado == "entrenando":
            self.ordenes.put("pausar")
            self.t_eta.setText("pausando al terminar el lote…")

    def reanudar(self):
        if self.proc is not None and self.estado == "pausado":
            self.ordenes.put("reanudar")
        elif self.proc is None:
            self.iniciar(reanudar=True)

    def detener(self):
        if self.proc is not None:
            self.ordenes.put("detener")
            self.t_eta.setText("deteniendo…")

    def cerrar(self):
        """Al cerrar la ventana: guarda y termina el proceso."""
        if self.proc is not None:
            self.ordenes.put("detener")
            self.proc.join(30)
            if self.proc.is_alive():
                self.proc.terminate()

    # ---------- mensajes del proceso ----------
    def _log(self, t):
        self.reg.appendPlainText(t)
        log("entrenamiento: " + t)

    def _leer(self):
        for _ in range(200):
            try:
                m = self.q.get_nowait()
            except queue.Empty:
                break
            self._mensaje(m)
        if self.proc is not None and not self.proc.is_alive() and self.q.empty():
            self._terminado()

    def _mensaje(self, m):
        t = m["tipo"]
        if t == "log":
            self._log(m["texto"])
        elif t == "progreso":
            total = m["vueltas"] * m["lotes"]
            self.barra.setRange(0, total)
            self.barra.setValue((m["vuelta"] - 1) * m["lotes"] + m["lote_n"])
            self.t_vuelta.setText(f"Vuelta {m['vuelta']} de {m['vueltas']}")
            self.t_detalle.setText(f"lote {m['lote_n']} de {m['lotes']} · tamaño de lote {m['lote']} · "
                                   f"{self.p.entreno.get('lado', 1024)}×{self.p.entreno.get('lado', 1024)}")
            self.t_eta.setText(f"Quedan ≈ {_tiempo(m['eta_s'])}")
        elif t == "vuelta":
            self.grafica.poner(m["historial"], int(self.p.entreno.get("vueltas", 80)))
            hist = m["historial"]
            i = max(range(len(hist)), key=lambda k: hist[k])
            self.vueltas.clear()
            self.vueltas.addItem(f"Vuelta {i + 1} · {hist[i]:.1f} %  — mejor")
            self.vueltas.addItem(f"Vuelta {len(hist)} · {hist[-1]:.1f} %  — última (para reanudar)")
            if m["es_mejor"]:
                self.modelo_nuevo.emit()
        elif t == "ejemplo":
            for (im, pie), png, txt in zip(self.ej, m["png"], ("Antes (original)", "Mi edición (objetivo)",
                                                               f"Modelo · vuelta {m['vuelta']}")):
                im.poner(QImage.fromData(png))
                pie.setText(txt)
            self.t_ejemplos.setText(f"Ejemplos de la vuelta {m['vuelta']}")
        elif t == "estado":
            self._poner_estado(m["estado"])
            if m["estado"] == "pausado":
                self.t_eta.setText("Pausado · se guardó la última vuelta")
        elif t == "lote":
            self.t_detalle.setText(f"memoria llena: tamaño de lote bajado a {m['lote']}")
        elif t == "fin":
            self._log(("terminado" if m["motivo"] == "terminado" else "detenido") +
                      (f" · mejor parecido {m['mejor']:.1f} %" if m.get("mejor", float("-inf")) > -1e9 else ""))
            self.t_eta.setText("Terminado" if m["motivo"] == "terminado" else "Detenido · puedes reanudar")
        elif t == "error":
            self._log("ERROR: " + m["texto"])
            log(m.get("detalle", ""))
            self.t_eta.setText(f'<span style="color:{NARANJA}">Se detuvo por un error (ver registro)</span>')
            aviso(self, "Entrenamiento", "El entrenamiento se detuvo:\n\n" + m["texto"])

    def _terminado(self):
        self.reloj.stop()
        self.proc.join(5)
        self.proc = None
        texto = self.t_eta.text()
        self._poner_estado("parado")
        self.t_eta.setText(texto)
        self.modelo_nuevo.emit()


__all__ = ["Paso3", "GRIS"]
