"""Ventana «Preparando el Entrenador»: instala PyTorch y lo demás dentro del venv, revisa que
PyTorch vea la GTX 1650 y crea el acceso en el menú. Todo corre en procesos aparte (QProcess),
así que la ventana nunca se congela. Cada línea va también a la terminal y a registros/."""
import json
import re
import time

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import acceso, instalar, rutas, sistema
from .estilo import GRIS, NARANJA, ROJO, VERDE, Fondo, boton_principal, etiqueta, tarjeta

ICONOS = {"espera": ("○", GRIS), "trabajo": ("…", VERDE), "ok": ("✓", VERDE),
          "aviso": ("!", NARANJA), "error": ("✕", ROJO)}
PROGRESO = re.compile(r"Progress (\d+) of (\d+)")
ESPACIO_MINIMO_GB = 6


class Fila(QWidget):
    def __init__(self, titulo):
        super().__init__()
        self.icono = QLabel()
        self.icono.setFixedWidth(28)
        self.icono.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.titulo = etiqueta(titulo, "fuerte")
        self.detalle = etiqueta("pendiente", "lbl", ajustar=True)
        self.barra = QProgressBar()
        self.barra.setTextVisible(False)
        self.barra.hide()
        texto = QVBoxLayout()
        texto.setSpacing(2)
        texto.addWidget(self.titulo)
        texto.addWidget(self.detalle)
        texto.addWidget(self.barra)
        fila = QHBoxLayout(self)
        fila.setContentsMargins(0, 8, 0, 8)
        fila.addWidget(self.icono)
        fila.addLayout(texto, 1)
        self.estado("espera")

    def estado(self, est, detalle=None):
        simbolo, color = ICONOS[est]
        self.icono.setText(f'<span style="color:{color};font-size:18px;font-weight:700">{simbolo}</span>')
        self.titulo.setStyleSheet(f"color:{GRIS};" if est == "espera" else "")
        if detalle is not None:
            self.detalle.setText(detalle)
        if est != "trabajo":
            self.barra.hide()

    def progreso(self, hecho, total):
        self.barra.show()
        self.barra.setRange(0, max(total, 1))
        self.barra.setValue(min(hecho, total))


class Arranque(Fondo):
    listo = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nítido Entrenador · Preparando")
        self.resize(920, 900)
        self.proceso = None
        self.salida = ""
        self.indice = "cpu"
        self.info = {}
        self.gpu = {}
        rutas.REGISTROS.mkdir(parents=True, exist_ok=True)
        self.archivo_registro = rutas.REGISTROS / time.strftime("arranque-%Y%m%d-%H%M%S.log")

        t = tarjeta()
        exterior = QVBoxLayout(t)
        exterior.setContentsMargins(36, 32, 36, 28)
        exterior.setSpacing(14)
        # el contenido se desplaza si no cabe (avisos largos o el registro abierto); los botones quedan fijos
        contenido = QWidget()
        contenido.setObjectName("transparente")
        caja = QVBoxLayout(contenido)
        caja.setContentsMargins(0, 0, 8, 0)
        caja.setSpacing(14)
        desplazable = QScrollArea()
        desplazable.setObjectName("transparente")
        desplazable.setWidgetResizable(True)
        desplazable.setFrameShape(QFrame.NoFrame)
        desplazable.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        desplazable.setWidget(contenido)
        desplazable.viewport().setAutoFillBackground(False)
        exterior.addWidget(desplazable, 1)
        caja.addWidget(etiqueta("Primera vez · solo ocurre una vez", "lbl"))
        caja.addWidget(etiqueta("Preparando el Entrenador", "h1"))

        self.filas = {}
        for clave, titulo in [("python", "Python del sistema"), ("driver", "Driver de NVIDIA"),
                              ("venv", "Entorno virtual"), ("torch", "PyTorch"),
                              ("deps", "PySide6, psutil, pynvml, numpy, pillow"),
                              ("gpu", "¿PyTorch ve la GTX 1650?"), ("acceso", "Acceso en el menú de aplicaciones")]:
            self.filas[clave] = Fila(titulo)
            caja.addWidget(self.filas[clave])

        self.aviso = tarjeta()
        self.aviso.setObjectName("aviso")
        self.aviso.setGraphicsEffect(None)
        av = QVBoxLayout(self.aviso)
        av.setContentsMargins(16, 12, 16, 12)
        av.addWidget(etiqueta('<span style="color:%s">!</span>  Si PyTorch no ve la NVIDIA' % NARANJA, "fuerte"))
        self.aviso_texto = etiqueta("", None, ajustar=True)
        av.addWidget(self.aviso_texto)
        self.aviso.hide()
        caja.addWidget(self.aviso)

        self.registro = QPlainTextEdit()
        self.registro.setReadOnly(True)
        self.registro.setMaximumBlockCount(4000)
        self.registro.setMinimumHeight(180)
        self.registro.hide()
        caja.addWidget(self.registro, 1)

        botones = QHBoxLayout()
        self.b_registro = QPushButton("Ver registro")
        self.b_registro.clicked.connect(self._alternar_registro)
        self.b_reintentar = QPushButton("Reintentar")
        self.b_reintentar.clicked.connect(self.comenzar)
        self.b_reintentar.hide()
        self.b_revisar = QPushButton("Revisar de nuevo")
        self.b_revisar.clicked.connect(self._probar_gpu)
        self.b_revisar.hide()
        self.b_cpu = QPushButton("Seguir solo con el procesador")
        self.b_cpu.clicked.connect(self._seguir_con_cpu)
        self.b_cpu.hide()
        self.b_abrir = boton_principal(QPushButton("Abrir el Entrenador"))
        self.b_abrir.setEnabled(False)
        self.b_abrir.clicked.connect(self.listo.emit)
        for b in (self.b_registro, self.b_reintentar, self.b_revisar, self.b_cpu):
            botones.addWidget(b)
        botones.addStretch(1)
        botones.addWidget(self.b_abrir)
        exterior.addLayout(botones)

        fuera = QVBoxLayout(self)
        fuera.setContentsMargins(40, 40, 40, 40)
        fuera.addWidget(t)

    # ---------- registro ----------
    def log(self, texto):
        for linea in texto.splitlines():
            print(f"[arranque] {linea}", flush=True)
            self.registro.appendPlainText(linea)
        with open(self.archivo_registro, "a", encoding="utf-8") as f:
            f.write(texto.rstrip("\n") + "\n")

    def _alternar_registro(self):
        self.registro.setVisible(not self.registro.isVisible())
        self.b_registro.setText("Ocultar registro" if self.registro.isVisible() else "Ver registro")

    # ---------- pasos ----------
    def comenzar(self):
        self.b_reintentar.hide()
        self.log(f"== Nítido Entrenador · arranque {time.strftime('%Y-%m-%d %H:%M:%S')}")
        self.info = info = sistema.resumen()
        self.log(json.dumps(info, ensure_ascii=False, indent=1))

        py = info["python"]
        self.filas["python"].estado("ok", f"Python {py['version']} · {info['sistema']['nombre']}")

        nv = info["nvidia"]
        modo = sistema.MODOS.get(info["modo_graficos"] or "", info["modo_graficos"] or "no se pudo leer")
        if nv.get("ok"):
            self.indice = instalar.elegir_indice(nv.get("cuda_max"))
            extra = "" if self.indice != "cpu" else " · driver muy viejo para PyTorch con CUDA"
            self.filas["driver"].estado("ok" if self.indice != "cpu" else "aviso",
                                        f"{nv['nombre']} · driver {nv['driver']} · CUDA hasta {nv.get('cuda_max')}"
                                        f" · modo de gráficos: {modo}{extra}")
        else:
            self.indice = "cpu"
            self.filas["driver"].estado("aviso", f"No responde · modo de gráficos: {modo}. "
                                                  "Instalo PyTorch para procesador.")

        libre = sistema.disco_libre_gb(rutas.RAIZ)
        texto = f"{rutas.VENV}" + (f" · {libre:.0f} GB libres" if libre is not None else "")
        if libre is not None and libre < ESPACIO_MINIMO_GB:
            self.filas["venv"].estado("aviso", texto + f" · se necesitan unos {ESPACIO_MINIMO_GB} GB")
        else:
            self.filas["venv"].estado("ok", texto)

        self.cola = list(instalar.pasos(self.indice))
        self._siguiente()

    def _siguiente(self):
        if not self.cola:
            self.filas["torch"].estado("ok", f"PyTorch {instalar.TORCH} ({self.indice}) instalado")
            self.filas["deps"].estado("ok", "instalado con versiones fijas (requisitos.txt)")
            self._probar_gpu()
            return
        fila, texto, cmd = self.cola.pop(0)
        if fila == "deps":
            self.filas["torch"].estado("ok", f"PyTorch {instalar.TORCH} ({self.indice}) instalado")
        self.fila_actual = self.filas[fila]
        self.fila_actual.estado("trabajo", texto)
        self._correr(cmd, self._fin_paso)

    def _correr(self, cmd, al_terminar):
        self.log("$ " + " ".join(cmd))
        self.salida = ""
        self._resto = ""
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        p.setProcessEnvironment(env)
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyReadStandardOutput.connect(self._leer)
        p.finished.connect(lambda code, _st: al_terminar(code))
        p.errorOccurred.connect(lambda e: self.log(f"error al lanzar el proceso: {e}"))
        self.proceso = p
        p.start(cmd[0], cmd[1:])

    def _leer(self):
        texto = bytes(self.proceso.readAllStandardOutput()).decode("utf-8", "replace")
        self.salida += texto
        texto = (self._resto + texto).replace("\r", "\n")
        *lineas, self._resto = texto.split("\n")
        normales = []
        for linea in lineas:
            m = PROGRESO.search(linea)
            if m:
                self.fila_actual.progreso(int(m.group(1)), int(m.group(2)))
            elif linea.strip():
                normales.append(linea)
        if normales:
            self.log("\n".join(normales))

    def _fin_paso(self, code):
        self.proceso = None
        if code != 0:
            self.fila_actual.estado("error", "Falló. Revisa tu conexión a internet y pulsa «Reintentar»; "
                                             "si sigue, mándame el registro.")
            self.registro.show()
            self.b_registro.setText("Ocultar registro")
            self.b_reintentar.show()
            self.log(f"== el paso terminó con código {code}")
            return
        self._siguiente()

    def _probar_gpu(self):
        self.b_revisar.hide()
        self.fila_actual = self.filas["gpu"]
        self.fila_actual.estado("trabajo", "Probando una multiplicación en la tarjeta…")
        self._correr([str(rutas.VENV_PY), "-c", instalar.PRUEBA_GPU], self._fin_gpu)

    def _fin_gpu(self, _code):
        self.proceso = None
        try:
            self.gpu = json.loads(self.salida.strip().splitlines()[-1])
        except (ValueError, IndexError):
            self.gpu = {"error": "sin respuesta"}
        self.log("prueba de GPU: " + json.dumps(self.gpu, ensure_ascii=False))
        if self.gpu.get("disponible") and self.gpu.get("prueba"):
            self.filas["gpu"].estado("ok", f"Sí: {self.gpu['nombre']} · {self.gpu['capacidad']} · "
                                           f"{self.gpu['vram_gb']} GB · CUDA {self.gpu['cuda']}")
            self.aviso.hide()
            self.b_cpu.hide()
            cfg = rutas.leer_config()
            cfg["usar_cpu"] = False
            rutas.guardar_config(cfg)
            self._crear_acceso()
            self._terminar()
        else:
            self.filas["gpu"].estado("aviso", "No. " + (self.gpu.get("error") or "torch.cuda no encuentra la tarjeta"))
            self.aviso_texto.setText("\n\n".join(sistema.consejos_gpu(self.info["nvidia"], self.info["modo_graficos"],
                                                                     torch_ve=False)))
            self.aviso.show()
            self.b_revisar.show()
            self.b_cpu.show()
            self._crear_acceso()

    def _crear_acceso(self):
        try:
            destino = acceso.crear_acceso()
            self.filas["acceso"].estado("ok", f"Listo: búscalo como «Nítido Entrenador» ({destino})")
        except OSError as e:
            self.filas["acceso"].estado("aviso", f"No se pudo crear: {e}")
        self.log(self.filas["acceso"].detalle.text())

    def _seguir_con_cpu(self):
        cfg = rutas.leer_config()
        cfg["usar_cpu"] = True
        rutas.guardar_config(cfg)
        self.filas["gpu"].estado("aviso", "Se usará solo el procesador (lo puedes cambiar después en Entrenamiento)")
        self.b_cpu.hide()
        self.b_revisar.hide()
        self._terminar()

    def _terminar(self):
        instalar.escribir_marca({"indice": self.indice, "torch": instalar.TORCH, "gpu": self.gpu,
                                 "python": self.info["python"]["version"], "sistema": self.info["sistema"]["nombre"]})
        self.log("== entorno listo")
        self.b_abrir.setEnabled(True)
        self.b_abrir.setFocus()

    def closeEvent(self, e):
        if self.proceso is not None:
            self.proceso.kill()
            self.proceso.waitForFinished(3000)
        super().closeEvent(e)

