"""La ventana principal: menús, barra lateral con los 5 pasos, el paso abierto y el monitor."""
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QMainWindow, QPlainTextEdit, QPushButton, QSpinBox,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from .. import VERSION, acceso, instalar, proyecto, rutas
from ..registro import log
from .comunes import aviso, mensaje, pregunta, transparente
from .estilo import GRIS, NARANJA, ROJO, VERDE, con_clase, etiqueta
from .estilo import pintar_fondo
from .lateral import Lateral
from .monitor import Monitor
from .pasos.paso1 import Paso1
from .pasos.paso2 import Paso2
from .pasos.paso3 import Paso3
from .pasos.paso4 import Paso4
from .pasos.paso5 import Paso5

AYUDA_NVIDIA = (
    "<p><b>Para que PyTorch use la GTX 1650 en Pop!_OS:</b></p>"
    "<ol><li>En el menú del sistema (arriba a la derecha) elige el modo de gráficos <b>«Híbrido»</b> o "
    "<b>«NVIDIA»</b>. En «Integrado» la tarjeta queda apagada.</li>"
    "<li>Reinicia la laptop.</li>"
    "<li>Si falta el driver: <code>sudo apt install system76-driver-nvidia</code> y reinicia.</li>"
    "<li>Vuelve a correr <code>bash instalar.sh</code> para que revise la tarjeta.</li></ol>"
    "<p>Con el modo «Híbrido» basta: el entrenamiento usa la NVIDIA aunque la pantalla use la Intel.</p>")
AYUDA_SDK = ("<p>No hace falta que lo consigas tú. En el <b>paso 5 · Mandar al teléfono</b>, pulsa "
             "<b>«Instalar SDK»</b>: el Entrenador descarga de Qualcomm <b>QAIRT 2.42.0.251225</b> (la misma versión que "
             "usa Nítido, más de 1 GB, sin cuenta), comprueba que el ZIP esté completo, guarda su huella sha256 y le "
             "prepara un Python 3.10 propio.</p><p>Solo necesita una vez, en una terminal:<br>"
             "<code>sudo apt install libc++1 libc++abi1 libunwind8</code></p>")


class Ventana(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nítido Entrenador")
        self.setMinimumSize(1280, 720)
        self.p = None

        central = transparente(QWidget())
        fila = QHBoxLayout(central)
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(0)
        self.lateral = Lateral()
        fila.addWidget(self.lateral)
        self.pila = QStackedWidget()
        self.pila.setObjectName("transparente")
        self.pasos = [Paso1(), Paso2(), Paso3(), Paso4(), Paso5()]
        for p in self.pasos:
            self.pila.addWidget(p)
            p.cambio.connect(self._guardar)
        for i, p in enumerate(self.pasos[:-1], start=2):
            p.siguiente.connect(lambda n=i: self.ir_a(n))
        cont = transparente(QWidget())
        cv = QVBoxLayout(cont)
        cv.setContentsMargins(32, 26, 32, 22)
        cv.addWidget(self.pila)
        fila.addWidget(cont, 1)
        self.monitor = Monitor()
        fila.addWidget(self.monitor)
        self.setCentralWidget(central)

        p1, p2, p3, p4, p5 = self.pasos
        p1.preparados.connect(lambda idx: (p3.poner_indice(idx), self.ir_a(self.pila.currentIndex() + 1, guardar=False)))
        p3.estado_cambio.connect(self._estado_entreno)
        p3.antes_de_entrenar = p4.modelo_cambio  # suelta el modelo que el paso 4 tenga en la tarjeta
        p3.modelo_nuevo.connect(lambda: (p4.modelo_cambio(), p5.actualizar(), self.ir_a(self.pila.currentIndex() + 1, guardar=False)))
        self.lateral.elegir_paso.connect(self.ir_a)
        self.lateral.cambiar_proyecto.connect(self._menu_cambiar)
        self.lateral.abrir_ajustes.connect(self._limites)
        self.lateral.abrir_registro.connect(self._ver_registro)

        marca = instalar.leer_marca() or {}
        self.estado_izq = QLabel(f"venv activo · Python {marca.get('python', '?')} · PyTorch {marca.get('torch', '?')}"
                                 f" ({marca.get('indice', '?')})")
        self.estado_der = QLabel("")
        self.statusBar().addWidget(self.estado_izq, 1)
        self.statusBar().addPermanentWidget(self.estado_der)
        self.statusBar().setSizeGripEnabled(False)

        self._menus()
        p = proyecto.ultimo()
        if p is None:
            p = proyecto.crear("Mi edición")
            log(f"proyecto nuevo: {p.ruta}")
        self.abrir_proyecto(p)

    def paintEvent(self, _):
        pintar_fondo(self)

    # ---------- menús ----------
    def _accion(self, menu, texto, func=None, atajo=None, activa=True, aviso=None, marcable=None):
        a = QAction(texto, self)
        if atajo:
            a.setShortcut(QKeySequence(atajo))
        if marcable is not None:
            a.setCheckable(True)
            a.setChecked(marcable)
        if func:
            a.triggered.connect(func)
        a.setEnabled(activa)
        if aviso:
            a.setToolTip(aviso)
            a.setStatusTip(aviso)
        menu.addAction(a)
        return a

    def _menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&Archivo")
        self._accion(m, "Nuevo proyecto…", self._nuevo, "Ctrl+N")
        self._accion(m, "Abrir proyecto…", self._menu_cambiar, "Ctrl+O")
        self.recientes = m.addMenu("Proyectos recientes")
        self.recientes.aboutToShow.connect(self._llenar_recientes)
        m.addSeparator()
        self._accion(m, "Abrir carpeta del proyecto",
                     lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.p.ruta))))
        m.addSeparator()
        self._accion(m, "Salir", self.close, "Ctrl+Q")

        m = mb.addMenu("&Proyecto")
        self._accion(m, "Renombrar…", self._renombrar)
        self._accion(m, "Duplicar", self._duplicar)
        m.addSeparator()
        self._accion(m, "Exportar copia del modelo (.pt)…", self._exportar_pt)
        m.addSeparator()
        self._accion(m, "Borrar proyecto…", self._borrar)

        m = mb.addMenu("&Entrenamiento")
        p3 = self.pasos[2]
        self.a_iniciar = self._accion(m, "Iniciar", lambda: (self.ir_a(3), p3.iniciar(False)), "F5")
        self.a_pausar = self._accion(m, "Pausar", p3.pausar, "F6")
        self.a_reanudar = self._accion(m, "Reanudar desde la última vuelta", lambda: (self.ir_a(3), p3.reanudar()))
        self.a_detener = self._accion(m, "Detener", p3.detener)
        m.addSeparator()
        self._accion(m, "Ajustes avanzados…", self._ajustes_avanzados)
        self.a_cpu = self._accion(m, "Usar solo el procesador", self._usar_cpu,
                                  marcable=bool(rutas.leer_config().get("usar_cpu")))

        m = mb.addMenu("&Herramientas")
        self._accion(m, "Revisar equipo", self._revisar_equipo)
        self._accion(m, "Reinstalar dependencias", lambda: mensaje(
            self, "Reinstalar dependencias", "Cierra el Entrenador y, en una terminal dentro de la carpeta "
            f"<code>{rutas.RAIZ}</code>, corre:<br><br><code>bash instalar.sh</code>"))
        m.addSeparator()
        self._accion(m, "SDK de Qualcomm…", lambda: self.ir_a(5))
        self._accion(m, "Autoprueba (revisar toda la app)…", self.autoprueba, "Ctrl+T")
        m.addSeparator()
        self._accion(m, "Crear acceso en el menú", self._crear_acceso)
        self._accion(m, "Límites de temperatura…", self._limites)

        m = mb.addMenu("&Ver")
        self._accion(m, "Monitor siempre visible", self.monitor.setVisible, marcable=True)
        self._accion(m, "Registro de la terminal", self._ver_registro, "Ctrl+L")
        m.addSeparator()
        self._accion(m, "Pantalla completa", self._pantalla_completa, "F11")

        m = mb.addMenu("A&yuda")
        self._accion(m, "Activar la NVIDIA en Pop!_OS", lambda: mensaje(self, "NVIDIA", AYUDA_NVIDIA))
        self._accion(m, "Conseguir el SDK de Qualcomm", lambda: (self.ir_a(5), mensaje(self, "SDK de Qualcomm", AYUDA_SDK)))
        m.addSeparator()
        self._accion(m, "Acerca de Nítido Entrenador", lambda: mensaje(
            self, "Acerca de", f"<b>Nítido Entrenador {VERSION}</b><br>Entrena tus modelos de foto en tu PC y los "
            "manda a Nítido. Tus fotos nunca salen de tu computadora."))

    # ---------- proyecto ----------
    def abrir_proyecto(self, p):
        if self.pasos[2].proc is not None:
            mensaje(self, "Proyecto", "Detén el entrenamiento antes de cambiar de proyecto.")
            return
        self.p = p
        self.pasos[2].poner_indice(None)
        self.lateral.poner_proyecto(p)
        self.estado_der.setText(f"Proyecto en {p.ruta}")
        self.pasos[0].set_proyecto(p)
        for paso in self.pasos[2:]:
            paso.set_proyecto(p)
        self.ir_a(p.paso or 1)
        log(f"proyecto abierto: {p.nombre} ({p.ruta})")

    def _guardar(self):
        if self.p:
            self.p.guardar()

    def ir_a(self, n, guardar=True):
        n = max(1, min(5, int(n)))
        if n == 2:
            p1 = self.pasos[0]
            self.pasos[1].set_proyecto(self.p, p1.indice, p1.primera_foto())
        self.pila.setCurrentIndex(n - 1)
        if guardar and self.p.paso != n:
            self.p.paso = n
            self._guardar()
        self.lateral.poner_paso(n, self._hechos())

    def _hechos(self):
        """Pasos terminados de verdad (no solo visitados)."""
        h = set()
        idx = self.pasos[0].indice
        if idx and any(e["estado"] != "apartado" for e in idx["pares"]):
            h |= {1, 2}
        if (self.p.ruta / "modelo" / "mejor.pt").exists():
            h |= {3, 4}
        if (self.p.ruta / "npu" / "mi_edicion" / "mi_edicion.bin").exists():
            h.add(5)
        return h

    def _nuevo(self):
        nombre, ok = QInputDialog.getText(self, "Nuevo proyecto", "Nombre del proyecto:", text="Mi edición")
        if ok and nombre.strip():
                self.abrir_proyecto(proyecto.crear(nombre))

    def _menu_cambiar(self):
        todos = proyecto.listar()
        nombres = [f"{p.nombre}   ({p.ruta.name})" for p in todos] + ["＋ Nuevo proyecto…"]
        actual = next((i for i, p in enumerate(todos) if p.ruta == self.p.ruta), 0)
        elegido, ok = QInputDialog.getItem(self, "Cambiar proyecto", "Proyecto:", nombres, actual, False)
        if not ok:
            return
        i = nombres.index(elegido)
        if i == len(todos):
            self._nuevo()
        elif todos[i].ruta != self.p.ruta:
                self.abrir_proyecto(todos[i])

    def _llenar_recientes(self):
        self.recientes.clear()
        for p in proyecto.listar()[:8]:
            a = self.recientes.addAction(p.nombre)
            a.triggered.connect(lambda _=False, q=p: self.abrir_proyecto(q))

    def _renombrar(self):
        nombre, ok = QInputDialog.getText(self, "Renombrar proyecto", "Nombre nuevo:", text=self.p.nombre)
        if ok and nombre.strip():
            proyecto.renombrar(self.p, nombre)
            self.lateral.poner_proyecto(self.p)

    def _duplicar(self):
        self.abrir_proyecto(proyecto.duplicar(self.p))

    def _borrar(self):
        r = pregunta(self, "Borrar proyecto",
                                 f"¿Borrar el proyecto «{self.p.nombre}»?<br><br>Se borra su carpeta "
                                 f"<code>{self.p.ruta}</code> con lo que el Entrenador haya preparado y entrenado. "
                                 "<b>Tus fotos originales no se tocan.</b>")
        if not r:
            return
        proyecto.borrar(self.p)
        log(f"proyecto borrado: {self.p.ruta}")
        self.abrir_proyecto(proyecto.ultimo() or proyecto.crear("Mi edición"))

    # ---------- entrenamiento ----------
    def _estado_entreno(self, e):
        self.a_iniciar.setEnabled(e == "parado")
        self.a_pausar.setEnabled(e == "entrenando")
        self.a_detener.setEnabled(e in ("entrenando", "pausado"))
        self.estado_der.setText(f"Proyecto en {self.p.ruta}" + {"entrenando": " · entrenando", "pausado": " · pausado"}
                                .get(e, ""))

    def _ajustes_avanzados(self):
        en = self.p.entreno
        tipo_guardado = en.get("tipo", "color")
        # «forma y luego color» se muestra como la tarjeta 🌀 con el plan elegido
        tipo_actual = "deformacion" if tipo_guardado == "forma_color" else tipo_guardado
        d = QDialog(self)
        d.setWindowTitle("Ajustes avanzados del entrenamiento")
        d.setMinimumWidth(900)
        f = QFormLayout(d)
        f.setSpacing(14)

        # tipo de modelo: dos tarjetas elegibles
        tipos = {"deformacion": ("🌀 Deformación", "Mueve la piel y la ropa reales para cambiar la silueta, con "
                                                  "sombras ligeras. El ⭐ de tu proyecto anterior."),
                 "transformacion": ("Transformación", "Aprende a cambiar contenido, como la ropa. Pix2pix propio, "
                                                      "sin modelos de terceros."),
                 "color": ("Tono y color", "Solo ajusta color, tono y luz. Más chico y rápido.")}
        def tarjetas(opciones, alto=124):
            caja = QWidget()
            hl = QHBoxLayout(caja)
            hl.setContentsMargins(0, 0, 0, 0)
            botones = {}
            for clave, (titulo, desc) in opciones.items():
                b = QPushButton()
                b.setCheckable(True)
                b.setMinimumSize(200, alto)
                b.setStyleSheet(f"QPushButton{{text-align:left;padding:0;min-height:{alto}px}}"
                                "QPushButton:checked{border:2px solid #0B7A67;background:#E3F4F0}")
                vb = QVBoxLayout(b)
                vb.setContentsMargins(14, 10, 14, 10)
                vb.setSpacing(2)
                for texto, clase in ((titulo, "fuerte"), (desc, "lbl")):
                    l = etiqueta(texto, clase, ajustar=True)
                    l.setAttribute(Qt.WA_TransparentForMouseEvents)
                    vb.addWidget(l)
                botones[clave] = b
                hl.addWidget(b, 1)
            caja.setMinimumHeight(alto + 16)
            caja.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            return caja, botones

        caja_tipo, botones_tipo = tarjetas(tipos, 140)
        f.addRow("Tipo de modelo:", caja_tipo)
        # punto de partida (solo transformación): de cero o desde el modelo existente autorizado (terceros.py)
        caja_partida, botones_partida = tarjetas(
            {"cero": ("Desde cero", "Tu receta anterior (pix2pix). Sin modelos de terceros."),
             "existente": ("Modelo existente", "ResNet-34 ya entrenada (Apache-2.0). Mejor con pocos pares.")}, 124)
        nota_partida = etiqueta("El existente ya sabe de telas, cuerpos y luz; solo afina con tus pares. "
                                "Se baja una vez (87 MB, huella verificada).", "lbl", ajustar=True)
        col_partida = caja_partida
        f.addRow("Punto de partida:", col_partida)
        f.addRow("", nota_partida)
        d.partida = en.get("partida", "cero")

        def elegir_partida(k):
            d.partida = k
            for kk, bb_ in botones_partida.items():
                bb_.setChecked(kk == k)
            fijo = k == "existente" and d.tipo in ("transformacion", "deformacion")
            base.setEnabled(not fijo)
            i_fijo = base.findData(-1)
            if fijo and i_fijo < 0:
                base.addItem("Fijo con el modelo existente", -1)
                i_fijo = base.count() - 1
            if fijo:
                d.base_previa = base.currentIndex() if base.currentData() != -1 else getattr(d, "base_previa", 0)
                base.setCurrentIndex(i_fijo)
            elif i_fijo >= 0:
                base.removeItem(i_fijo)
                base.setCurrentIndex(max(0, getattr(d, "base_previa", base.count() - 1)))
        for k, b in botones_partida.items():
            b.clicked.connect(lambda _=False, k=k: elegir_partida(k))

        lado, vueltas, lote, base = QComboBox(), QSpinBox(), QSpinBox(), QComboBox()
        for x in (512, 768, 1024):
            lado.addItem(f"{x}×{x}", x)
        vueltas.setRange(5, 1000)
        lote.setRange(1, 16)
        for w in (lado, vueltas, lote, base):
            w.setMinimumHeight(36)
        etapas = QComboBox()
        etapas.addItem("Forma y luego color (recomendado)", "forma_color")
        etapas.addItem("Por etapas: forma y luego sombras", "etapas")
        etapas.addItem("Todo junto: forma y sombras desde el principio", "junto")
        etapas.setMinimumHeight(36)
        etapas.setCurrentIndex(0 if tipo_guardado == "forma_color" else (1 if en.get("etapas", True) else 2))
        f.addRow("Plan:", etapas)
        nota_etapas = etiqueta("Primero 🌀 estira o mueve tu foto real; luego otra red pinta color y tela sobre la "
                               "foto ya estirada. Se detiene solo si deja de mejorar.", "lbl", ajustar=True)
        textos_plan = {"forma_color": nota_etapas.text(),
                       "etapas": "Como tu plan «⭐ Silueta por etapas»: 60 % de las vueltas solo forma, después forma "
                                 "y sombras (color hasta ±10 %).",
                       "junto": "Forma y sombras desde la 1.ª vuelta (color hasta ±10 %)."}
        etapas.currentIndexChanged.connect(lambda _: nota_etapas.setText(textos_plan[etapas.currentData()]))
        nota_etapas.setText(textos_plan[etapas.currentData()])
        f.addRow("", nota_etapas)
        f.addRow("Tamaño de trabajo:", lado)
        f.addRow("Vueltas:", vueltas)
        f.addRow("Lote inicial:", lote)
        f.addRow("Tamaño del modelo:", base)
        TAMANOS = {"color": ((16, "Chico (más rápido)"), (24, "Normal"), (32, "Grande (más detalle, más lento)")),
                   "transformacion": ((32, "Chico (más rápido)"), (48, "Mediano"),
                                      (64, "Como tu proyecto anterior (recomendado)")),
                   "deformacion": ((32, "Chico (más rápido)"), (48, "Mediano"),
                                   (64, "Como tu proyecto anterior (recomendado)"))}
        SUGERIDO = {"color": {"lado": 768, "vueltas": 80, "lote": 4, "base": 24},
                    "transformacion": {"lado": 512, "vueltas": 90, "lote": 1, "base": 64},
                    "deformacion": {"lado": 512, "vueltas": 150, "lote": 1, "base": 64},
                    "forma_color": {"lado": 512, "vueltas": 150, "lote": 1, "base": 64}}

        def poner(tipo, valores):
            for k, b in botones_tipo.items():
                b.setChecked(k == tipo)
            lado.setCurrentIndex(max(0, lado.findData(int(valores.get("lado", 768)))))
            vueltas.setValue(int(valores.get("vueltas", 80)))
            lote.setValue(int(valores.get("lote", 4)))
            base.clear()
            for v, t in TAMANOS[tipo]:
                base.addItem(t, v)
            i = base.findData(int(valores.get("base", 0)))
            base.setCurrentIndex(i if i >= 0 else max(0, base.findData(SUGERIDO[tipo]["base"])))
            if tipo == "deformacion" and tipo != tipo_actual:
                etapas.setCurrentIndex(0)  # lo recomendado: forma y luego color
            d.tipo = tipo
            for w_, visible in ((col_partida, tipo != "color"), (nota_partida, tipo != "color"),
                                (etapas, tipo == "deformacion"), (nota_etapas, tipo == "deformacion")):
                w_.setVisible(visible)
                if f.labelForField(w_) is not None:
                    f.labelForField(w_).setVisible(visible)
            elegir_partida(d.partida)

        for k, b in botones_tipo.items():
            b.clicked.connect(lambda _=False, k=k: poner(k, en if k == tipo_actual else SUGERIDO[k]))
        poner(tipo_actual, en)

        nota = QLabel("Cambiar el tipo, el tamaño de trabajo o el del modelo empieza el entrenamiento de cero. "
                      "El modelo anterior no se borra: se guarda en «modelo-anterior-…» dentro del proyecto.")
        nota.setWordWrap(True)
        f.addRow(nota)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Guardar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() != QDialog.Accepted:
            return
        plan = etapas.currentData()
        tipo_final = "forma_color" if (d.tipo == "deformacion" and plan == "forma_color") else d.tipo
        nuevo = {"tipo": tipo_final, "lado": lado.currentData(), "vueltas": vueltas.value(), "lote": lote.value(),
                 "base": base.currentData() if base.currentData() != -1 else int(en.get("base", 64)), "receta": 2,
                 "partida": d.partida if d.tipo != "color" else "cero", "etapas": plan != "junto"}
        cambio_lado = nuevo["lado"] != int(en.get("lado", 768))
        de_cero = cambio_lado or nuevo["tipo"] != tipo_guardado or nuevo["base"] != int(en.get("base", 24)) \
            or nuevo["partida"] != en.get("partida", "cero")
        if de_cero:
            self._guardar_modelo_anterior()
        self.p.entreno = nuevo
        self._guardar()
        log(f"ajustes de entrenamiento: {self.p.entreno}")
        if cambio_lado:
            self.pasos[0].recargar()
        for paso in self.pasos[1:4]:
            if hasattr(paso, "set_proyecto") and paso is not self.pasos[1]:
                paso.set_proyecto(self.p)
        self.pasos[4].actualizar()
        self.ir_a(self.pila.currentIndex() + 1, guardar=False)

    def _guardar_modelo_anterior(self):
        """El entrenamiento empieza de cero, pero nada se borra: la carpeta modelo/ se renombra."""
        import time
        actual = self.p.ruta / "modelo"
        if actual.exists() and any(actual.iterdir()):
            destino = self.p.ruta / time.strftime("modelo-anterior-%Y%m%d-%H%M%S")
            actual.rename(destino)
            log(f"modelo anterior guardado en {destino}")

    def _exportar_pt(self):
        from PySide6.QtWidgets import QFileDialog
        import shutil
        origen = self.p.ruta / "modelo" / "mejor.pt"
        if not origen.exists():
            mensaje(self, "Exportar", "Todavía no hay un modelo entrenado.")
            return
        destino, _ = QFileDialog.getSaveFileName(self, "Guardar copia del modelo", str(origen.name), "PyTorch (*.pt)")
        if destino:
            shutil.copy2(origen, destino)

    # ---------- autoprueba ----------
    def autoprueba(self, cerrar_al_terminar=False):
        if self.pasos[2].proc is not None:
            mensaje(self, "Autoprueba", "Detén el entrenamiento antes de correr la autoprueba.")
            return
        d = DialogoAutoprueba(self, cerrar_al_terminar)
        d.show()
        d.comenzar()

    # ---------- herramientas ----------
    def _usar_cpu(self, activo):
        cfg = rutas.leer_config()
        cfg["usar_cpu"] = bool(activo)
        rutas.guardar_config(cfg)
        log("entrenar solo con el procesador: " + ("sí" if activo else "no"))

    def _revisar_equipo(self):
        marca = instalar.leer_marca() or {}
        gpu = marca.get("gpu") or {}
        if gpu.get("disponible"):
            txt = f"✓ PyTorch ve la tarjeta: <b>{gpu.get('nombre')}</b> · {gpu.get('capacidad')} · " \
                  f"{gpu.get('vram_gb')} GB · CUDA {gpu.get('cuda')}"
        else:
            txt = "! PyTorch no ve la tarjeta: se entrena con el procesador. " + AYUDA_NVIDIA
        mensaje(self, "Revisar equipo",
                                f"{txt}<br><br>PyTorch {marca.get('torch')} ({marca.get('indice')}) · Python "
                                f"{marca.get('python')} · {marca.get('sistema')}<br>Preparado el {marca.get('fecha')}"
                                "<br><br>Para revisar de nuevo, corre <code>bash instalar.sh</code>.")

    def _crear_acceso(self):
        try:
            d = acceso.crear_acceso()
            mensaje(self, "Acceso", f"Listo: búscalo como «Nítido Entrenador».<br><code>{d}</code>")
        except OSError as e:
            aviso(self, "Acceso", f"No se pudo crear: {e}")

    def _limites(self):
        cfg = rutas.leer_config()
        d = QDialog(self)
        d.setWindowTitle("Límites de temperatura")
        f = QFormLayout(d)
        f.addRow(QLabel("Arriba de estos límites, la temperatura se pinta en naranja en el monitor."))
        gpu, cpu = QSpinBox(), QSpinBox()
        for s, k in ((gpu, "limite_gpu_c"), (cpu, "limite_cpu_c")):
            s.setRange(60, 100)
            s.setSuffix(" °C")
            s.setValue(int(cfg.get(k, 85)))
            s.setMinimumHeight(36)
        f.addRow("Tarjeta (GPU):", gpu)
        f.addRow("Procesador (CPU):", cpu)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Guardar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() == QDialog.Accepted:
            cfg["limite_gpu_c"], cfg["limite_cpu_c"] = gpu.value(), cpu.value()
            rutas.guardar_config(cfg)
            log(f"límites de temperatura: GPU {gpu.value()} °C · CPU {cpu.value()} °C")

    def _ver_registro(self):
        d = QDialog(self)
        d.setWindowTitle("Registro de la terminal")
        d.resize(900, 520)
        v = QVBoxLayout(d)
        t = QPlainTextEdit("\n".join(log.lineas))
        t.setReadOnly(True)
        log.linea.connect(t.appendPlainText)
        d.finished.connect(lambda _: log.linea.disconnect(t.appendPlainText))
        v.addWidget(t)
        v.addWidget(QLabel(f"También se guarda en {log.archivo or rutas.REGISTROS}"))
        d.show()

    def _pantalla_completa(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def closeEvent(self, e):
        if self.pasos[2].proc is not None:
            r = pregunta(self, "Salir", "Hay un entrenamiento en marcha. Se guardará la última vuelta "
                                                    "y podrás reanudarlo después. ¿Salir?")
            if not r:
                e.ignore()
                return
            self.pasos[2].cerrar()
        self.pasos[0].detener()
        self.pasos[4].detener()
        for p in self.pasos:
            c = getattr(p, "cargador", None)
            if c:
                c.cancelar()
        super().closeEvent(e)




class _HiloAutoprueba(QThread):
    evento = Signal(str, dict)

    def run(self):
        from .. import autoprueba
        try:
            autoprueba.correr(lambda tipo, datos: self.evento.emit(tipo, datos))
        except Exception as e:  # noqa: BLE001
            self.evento.emit("fin", {"texto": f"La autoprueba se cayó: {e}", "archivo": "", "resumen": {}})


class DialogoAutoprueba(QDialog):
    """Corre la autoprueba y muestra cada resultado; el reporte queda en registros/ para mandármelo."""
    ICONOS = {"ok": ("✓", VERDE), "aviso": ("!", NARANJA), "falla": ("✕", ROJO), "omitido": ("–", GRIS)}

    def __init__(self, padre, cerrar_al_terminar=False):
        super().__init__(padre)
        self.cerrar_al_terminar = cerrar_al_terminar
        self.setWindowTitle("Autoprueba")
        self.resize(980, 720)
        v = QVBoxLayout(self)
        v.addWidget(etiqueta("Autoprueba de toda la app", "h2"))
        v.addWidget(etiqueta("Usa fotos inventadas (nunca las tuyas): prepara pares, entrena unas vueltas, aplica, "
                             "convierte, prueba el envío por Wi-Fi y mide tu tarjeta. Tarda unos minutos.", "lbl",
                             ajustar=True))
        self.lista = QVBoxLayout()
        v.addLayout(self.lista)
        self.actual = etiqueta("", "lbl")
        v.addWidget(self.actual)
        self.reg = QPlainTextEdit()
        self.reg.setReadOnly(True)
        self.reg.setMaximumBlockCount(4000)
        v.addWidget(self.reg, 1)
        fila = QHBoxLayout()
        self.t_fin = etiqueta("", None, ajustar=True)
        fila.addWidget(self.t_fin, 1)
        self.b_copiar = con_clase(QPushButton("Copiar resultado"), "pri")
        self.b_copiar.setEnabled(False)
        self.b_copiar.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.texto))
        self.b_carpeta = QPushButton("Abrir carpeta de registros")
        self.b_carpeta.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(rutas.REGISTROS))))
        b = QPushButton("Cerrar")
        b.clicked.connect(self.close)
        for w in (self.b_carpeta, self.b_copiar, b):
            fila.addWidget(w)
        v.addLayout(fila)
        self.texto = ""

    def comenzar(self):
        self.hilo = _HiloAutoprueba()
        self.hilo.evento.connect(self._evento)
        self.hilo.start()
        log("autoprueba iniciada")

    def _evento(self, tipo, d):
        if tipo == "inicio":
            self.actual.setText("Probando: " + d["nombre"] + "…")
            self.reg.appendPlainText("== " + d["nombre"])
        elif tipo == "log":
            self.reg.appendPlainText(d["texto"])
        elif tipo == "resultado":
            s, c = self.ICONOS[d["estado"]]
            detalle = d["detalle"].split("\n")[0]
            self.lista.addWidget(etiqueta(f'<span style="color:{c};font-weight:700">{s}</span>  <b>{d["nombre"]}</b> '
                                          f'<span style="color:{GRIS}">({d["segundos"]} s) · {detalle}</span>', None,
                                          ajustar=True))
            self.reg.appendPlainText(f"{s} {d['nombre']}: {d['detalle']}")
            log(f"autoprueba · {s} {d['nombre']}: {d['detalle']}")
        elif tipo == "fin":
            self.texto = d["texto"]
            self.actual.setText("")
            r = d.get("resumen") or {}
            self.t_fin.setText(f"<b>Listo:</b> {r.get('ok', 0)} bien, {r.get('aviso', 0)} avisos, {r.get('falla', 0)} "
                               f"fallas. Pulsa «Copiar resultado» y pégamelo en el chat, o mándame el archivo "
                               f"<code>{d.get('archivo', '')}</code>.")
            self.b_copiar.setEnabled(True)
            print("\n" + self.texto + f"\n\nReporte: {d.get('archivo', '')}", flush=True)
            if self.cerrar_al_terminar:
                QApplication.instance().quit()

    def closeEvent(self, e):
        if self.hilo.isRunning():
            r = pregunta(self, "Autoprueba", "La autoprueba sigue corriendo. ¿Esperar a que termine?")
            if r:
                e.ignore()
                return
        super().closeEvent(e)
