"""Entrenamiento en un proceso aparte (la ventana nunca se congela). Habla con la ventana por dos colas:
  salida: dicts {"tipo": "log"|"progreso"|"vuelta"|"ejemplo"|"estado"|"fin"|"error", ...}
  ordenes: "pausar" | "reanudar" | "detener"
Guarda en <proyecto>/modelo/: ultima.pt (para reanudar), mejor.pt (la vuelta más parecida) e historial.json.
"""
import io
import json
import math
import os
import queue
import random
import time
import traceback
from pathlib import Path

import numpy as np
from PIL import Image

# «Transformación»: la receta de tu proyecto anterior (Estudio IA, config.py y train.py): pix2pix ngf 64 con
# InstanceNorm, lote 1, Adam 2e-4 (0.5, 0.999), L1 ×100 contra juez ×1 (aquí 1 y 0.01), silueta ×20 (aquí 0.2),
# tasa fija la 1.ª mitad y bajando en línea recta la 2.ª, solo espejo (girar personas confunde)
AJUSTES_TIPO = {"color": {},
                "transformacion": {"lado": 512, "vueltas": 200, "lote": 1, "base": 64, "lr": 2e-4, "lr_juez": 2e-4,
                                   "peso_juez": 0.05, "calentamiento": 0.0, "peso_mse": 0.0, "peso_mse_juez": 0.0,
                                   "silueta": 0.2, "limitar_silueta": True, "peso_rasgos": 0.1, "decaimiento": "lineal", "recorte": 5.0,
                                   # de tu proyecto anterior: las zonas que cambian pesan 5 veces más,
                                   # aumentos geométricos leves y copia promediada (EMA)
                                   "peso_cambio": 4.0, "umbral_cambio": 0.05, "aumentos_leves": True,
                                   "ema": 0.999,
                                   # FP32: en la GTX 1650 (sin núcleos tensor) FP16 casi no acelera y aquí
                                   # producía valores inválidos (nan)
                                   "fp16": False}}
AJUSTES_TIPO["deformacion"] = dict(
    AJUSTES_TIPO["transformacion"],
    # tu «⭐ Recomendado: silueta natural» y tu plan «⭐ Silueta por etapas» (plan_fases.py / train.py):
    # L1 ×100, juez ×1, silueta ×20, suavidad ×50, color ×5, interior «suave» ×60 con franja de 6 %
    # (aquí todo dividido entre 100); 1.ª etapa solo forma (mueve hasta 8 %, sin color), 2.ª forma y sombras
    # (mueve hasta 10 %, color hasta 10 %); se pasa a la 2.ª a 60 % de las vueltas o antes si deja de mejorar
    peso_juez=0.01, suavidad=0.5, peso_color=0.05, interior=0.6, banda=0.06, etapas=True, etapa1=0.6,
    max_desp=0.10, max_color=0.10)
# plan «forma y luego color»: 1.ª fase la 🌀 sin color; 2.ª una red de color sobre la foto ya estirada
AJUSTES_TIPO["forma_color"] = dict(AJUSTES_TIPO["deformacion"], max_color=0.0, peso_juez_fase2=0.05)
AJUSTES_BASE = {"peso_juez_fase2": 0.05, "suavidad": 0.0, "peso_color": 0.0, "interior": 0.0, "banda": 0.06, "etapas": False,
                "etapa1": 0.6, "max_desp": 0.10, "max_color": 0.10, "paciencia": 25, "peso_rasgos": 0.0, "limitar_silueta": False, "margen_silueta": 0.04, "peso_mse": 10.0, "peso_mse_juez": 2.0, "silueta": 0.0, "decaimiento": "coseno", "peso_cambio": 0.0, "umbral_cambio": 0.05, "aumentos_leves": False, "ema": 0.0,
                "tipo": "color", "fp16": True, "lado": 768, "vueltas": 80, "lote": 4, "base": 24, "lr": 5e-4, "recorte": 0.5, "espejo": True, "giros": True,
                "usar_cpu": False, "semilla": 7}


def _cargar_png(ruta):
    return np.asarray(Image.open(ruta))


def aumento_leve(a, d, m, p=None):
    """Como en tu proyecto anterior, igual para el antes y el después: giro ±5°, escala ±5 %, desplazamiento
    ±3 % y brillo/contraste ±10 %. Lo que entra por las orillas al mover queda fuera de la máscara (no cuenta)."""
    import cv2
    h, w = a.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), random.uniform(-5, 5), random.uniform(0.95, 1.05))
    M[:, 2] += (random.uniform(-0.03, 0.03) * w, random.uniform(-0.03, 0.03) * h)
    a = cv2.warpAffine(a, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    d = cv2.warpAffine(d, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    m = cv2.warpAffine(m, M, (w, h), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    if p is not None:
        p = cv2.warpAffine(p, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    brillo, contraste = random.uniform(-0.1, 0.1) * 255, random.uniform(0.9, 1.1)
    sat = random.uniform(0.95, 1.05)  # saturación ±5 %
    desenfoque = random.random() < 0.10  # 10 % de las veces, un desenfoque muy leve

    def tono(x):
        x = (x.astype(np.float32) - 128) * contraste + 128 + brillo
        gris = x.mean(2, keepdims=True)
        x = np.clip(gris + (x - gris) * sat, 0, 255).astype(np.uint8)
        return cv2.GaussianBlur(x, (3, 3), 0.6) if desenfoque else x
    # recorte aleatorio de hasta 5 % en cada orilla y vuelta al tamaño (como «random_crop» de tu proyecto)
    iz, ar = random.randint(0, int(w * 0.05)), random.randint(0, int(h * 0.05))
    de, ab = w - random.randint(0, int(w * 0.05)), h - random.randint(0, int(h * 0.05))
    a = cv2.resize(a[ar:ab, iz:de], (w, h), interpolation=cv2.INTER_LINEAR)
    d = cv2.resize(d[ar:ab, iz:de], (w, h), interpolation=cv2.INTER_LINEAR)
    m = cv2.resize(m[ar:ab, iz:de], (w, h), interpolation=cv2.INTER_NEAREST)
    if p is not None:
        p = cv2.resize(p[ar:ab, iz:de], (w, h), interpolation=cv2.INTER_LINEAR)
    return tono(a), tono(d), m, p


class _Pares:
    def __init__(self, carpeta, entradas, espejo, giros, aumentar, leves=False):
        self.carpeta, self.entradas = Path(carpeta), entradas
        self.espejo, self.giros, self.aumentar = espejo, giros, aumentar
        self.leves = leves and aumentar

        self.variantes = (2 if (espejo and aumentar) else 1) * (4 if (giros and aumentar) else 1)

    def __len__(self):
        # cada vuelta ve cada par UNA vez, con una de sus variantes al azar: a lo largo de las vueltas
        # salen todas, y cada vuelta es 8 veces más rápida que recorrerlas todas
        return len(self.entradas)

    def __getitem__(self, i):
        import torch
        var = random.randrange(self.variantes)
        c = self.entradas[i]["clave"]
        a = _cargar_png(self.carpeta / f"{c}_a.png")
        d = _cargar_png(self.carpeta / f"{c}_d.png")
        m = _cargar_png(self.carpeta / f"{c}_m.png")
        ruta_p = self.carpeta / f"{c}_p.png"
        p = _cargar_png(ruta_p) if ruta_p.exists() else None  # la persona del «antes» (MediaPipe)
        if self.leves:
            a, d, m, p = aumento_leve(a, d, m, p)
        sin_p = p is None
        if sin_p:
            p = np.zeros_like(m)
        t = torch.from_numpy(np.concatenate([a, d, m[..., None], p[..., None]], 2)).permute(2, 0, 1).float() / 255
        if sin_p:
            t[7] = -1  # «no sé dónde está la persona»: se usa el método de fondo liso
        if self.variantes > 1:
            espejo, giro = divmod(var, 4) if self.giros and self.espejo else \
                ((var, 0) if self.espejo else (0, var))
            if espejo:
                t = torch.flip(t, [2])
            if giro:
                t = torch.rot90(t, giro, [1, 2])
        return t  # 8 canales: antes(3) después(3) máscara(1) persona(1, o −1 si no se sabe)


def _png(t):
    """Tensor 3×H×W 0–1 → PNG chico (para la ventana)."""
    arr = (t.clamp(0, 1).permute(1, 2, 0).cpu().numpy() * 255).round().astype(np.uint8)
    im = Image.fromarray(arr)
    im.thumbnail((420, 420))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def zona_cambio(antes, despues, umbral, ensanche=15):
    """1 donde el antes y el después difieren (ensanchada unos píxeles para incluir los bordes), 0 en lo demás."""
    import torch.nn.functional as F
    dif = (despues.float() - antes.float()).abs().mean(1, keepdim=True)
    zona = (dif > umbral).float()
    return F.max_pool2d(zona, ensanche, stride=1, padding=ensanche // 2)


def _veredictos(salida):
    """Normaliza la salida del juez: lista de (veredicto, rasgos) por juez."""
    return salida if isinstance(salida, list) else [(salida, [])]


def perdida_juez_generador(juez, x, falsa, objetivo, aj):
    """Engañar a los jueces (LSGAN) y, con dos jueces, que «vean» en tu foto lo mismo que en tu «después»
    (pareo de rasgos de pix2pixHD: telas y franjas más nítidas sin volverse borrosas)."""
    import torch
    falsos = _veredictos(juez(x, falsa))
    p = sum(((v.float() - 1) ** 2).mean() for v, _ in falsos) / len(falsos)
    total = aj["peso_juez"] * p
    if aj["peso_rasgos"] and falsos[0][1]:
        with torch.no_grad():
            reales = _veredictos(juez(x, objetivo))
        fm = sum(sum((rf.float() - rr.float()).abs().mean() for rf, rr in zip(f, r)) / len(f)
                 for (_, f), (_, r) in zip(falsos, reales)) / len(falsos)
        total = total + aj["peso_rasgos"] * fm
    return total


def perdida_juez(juez, x, objetivo, falsa):
    reales, falsos = _veredictos(juez(x, objetivo)), _veredictos(juez(x, falsa))
    return sum(0.5 * (((r.float() - 1) ** 2).mean() + (f.float() ** 2).mean())
               for (r, _), (f, _) in zip(reales, falsos)) / len(reales)


def _suavidad(flujo):
    """De tu proyecto anterior: castiga cambios bruscos del movimiento entre vecinos."""
    return (flujo[:, :, :, 1:] - flujo[:, :, :, :-1]).abs().mean() + (flujo[:, :, 1:] - flujo[:, :, :-1]).abs().mean()


def _rigidez(flujo, dentro):
    """De tu proyecto anterior (rigidez_interior): dentro del cuerpo el movimiento es parejo; el ajuste se
    concentra en la franja del contorno."""
    ix = dentro[:, :, :, 1:] * dentro[:, :, :, :-1]
    iy = dentro[:, :, 1:, :] * dentro[:, :, :-1, :]
    dx = (flujo[:, :, :, 1:] - flujo[:, :, :, :-1]).abs() * ix
    dy = (flujo[:, :, 1:, :] - flujo[:, :, :-1, :]).abs() * iy
    return dx.sum() / (ix.sum() * 2).clamp(min=1.0) + dy.sum() / (iy.sum() * 2).clamp(min=1.0)


def perdida_silueta(pred, objetivo, antes, m):
    """Que el contorno del cuerpo coincida con tu «después». Solo en fotos con fondo liso."""
    from . import modelo as M
    ref, liso = M.fondo(antes)
    if not bool(liso.any()):
        return pred.new_zeros(())
    k = liso.float()[:, None, None, None] * m
    return ((M.silueta(pred, ref) - M.silueta(objetivo, ref)).abs() * k).sum() / k.sum().clamp(min=1)


def parecido(pred, antes, despues, m):
    """Cuánto de tu edición reproduce el modelo, en %: 0 = deja la foto como estaba,
    100 = igual a tu «después». Dentro de la máscara que se le pase (foto sin relleno, o solo la zona que
    cambias). None si ahí casi no hubo cambio."""
    n = (m.sum() * 3).clamp(min=1)
    err_modelo = ((pred - despues).abs() * m).sum() / n
    err_sin_tocar = ((antes - despues).abs() * m).sum() / n
    if float(err_sin_tocar) < 1e-4:
        return None
    return float(100 * (1 - err_modelo / err_sin_tocar))


def proceso(carpeta_proyecto, ajustes, salida, ordenes, reanudar=False):
    """Punto de entrada del proceso hijo."""
    try:
        tipo = ajustes.get("tipo", "color")
        aj = dict(AJUSTES_BASE, **AJUSTES_TIPO.get(tipo, {}))
        aj.update(ajustes)
        if tipo in ("transformacion", "deformacion", "forma_color"):
            aj["giros"] = False
        _entrenar(Path(carpeta_proyecto), aj, salida, ordenes, reanudar)
    except Exception as e:  # noqa: BLE001
        salida.put({"tipo": "error", "texto": f"{e.__class__.__name__}: {e}", "detalle": traceback.format_exc()})


def _entrenar(carpeta, aj, salida, ordenes, reanudar):
    import torch
    from torch.utils.data import DataLoader

    from . import modelo as M

    def log(t):
        salida.put({"tipo": "log", "texto": t})

    random.seed(aj["semilla"])
    torch.manual_seed(aj["semilla"])
    indice = json.loads((carpeta / "preparados" / "indice.json").read_text(encoding="utf-8"))
    if indice["lado"] != aj["lado"]:
        raise RuntimeError(f"los pares están preparados a {indice['lado']} y se pidió {aj['lado']}; vuelve al paso 1")
    buenos = [e for e in indice["pares"] if e["estado"] != "apartado"]
    con_figura = any(e.get("figura") for e in buenos)
    con_persona = any(e.get("persona") for e in buenos)
    log("detector de personas: " + ("MediaPipe (selfie_multiclass), encontró a la persona en "
                                    f"{sum(1 for e in buenos if e.get('persona'))} de {len(buenos)} pares"
                                    if indice.get("detector") == "mediapipe" else indice.get("detector", "fondo liso")))
    entreno = [e for e in buenos if not e.get("reservado")]
    prueba = [e for e in buenos if e.get("reservado")] or buenos[:1]
    if not entreno:
        raise RuntimeError("no hay pares listos para entrenar")
    cuda = torch.cuda.is_available() and not aj["usar_cpu"]
    disp = torch.device("cuda" if cuda else "cpu")
    if not cuda:
        torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
    if cuda:
        libre, total = torch.cuda.mem_get_info()
        log(f"memoria de la tarjeta libre al empezar: {libre / 1e9:.1f} de {total / 1e9:.1f} GB")
    log(f"entrenando en {'la tarjeta: ' + torch.cuda.get_device_name(0) if cuda else 'el procesador'} · "
        f"{len(entreno)} pares para entrenar, {len(prueba)} para medir · {aj['lado']}×{aj['lado']}")

    dir_modelo = carpeta / "modelo"
    dir_modelo.mkdir(exist_ok=True)
    gan = aj["tipo"] in ("transformacion", "deformacion", "forma_color")
    amp = {"si": cuda and bool(aj["fp16"])}  # media precisión; se apaga sola si aparecen valores inválidos
    existente = gan and aj.get("partida") == "existente"
    if aj["tipo"] == "deformacion":
        arq = "deform_resnet34" if existente else "deform_pix2pix"
    elif aj["tipo"] == "forma_color":
        arq = "cascada_resnet34" if existente else "cascada_pix2pix"
    else:
        arq = "resnet34" if existente else None
    net = M.crear(aj["tipo"], 32 if existente else aj["base"], arq)
    deforma = isinstance(net, M.Deformacion)
    cascada = isinstance(net, M.Cascada)
    if deforma:
        net.poner_limites(aj["max_desp"], aj["max_color"])
    if aj["lado"] % M.multiplo(aj["tipo"], arq):
        raise RuntimeError(f"este modelo necesita un tamaño de trabajo múltiplo de {M.multiplo(aj['tipo'], arq)}")
    if existente and not (reanudar and (dir_modelo / "ultima.pt").exists()):
        from . import terceros
        n = net.cargar_existente(terceros.pesos(log))
        log(f"punto de partida: modelo existente {terceros.NOMBRE} (commit {terceros.COMMIT[:7]}, Apache-2.0) · "
            f"{n} capas copiadas al codificador · lo nuevo aprende a tu ritmo, lo existente 10 veces más despacio")
    net = net.to(disp)
    betas = (0.5, 0.999) if gan else (0.9, 0.999)
    if existente:  # lo ya aprendido se mueve despacio para no olvidarlo con tan pocos pares
        cod = {id(q) for m in net.codificador() for q in m.parameters()}
        opt = torch.optim.Adam([{"params": [q for q in net.parameters() if id(q) in cod], "lr": aj["lr"] * 0.1},
                                {"params": [q for q in net.parameters() if id(q) not in cod], "lr": aj["lr"]}],
                               betas=betas)
    else:
        opt = torch.optim.Adam(net.parameters(), lr=aj["lr"], betas=betas)
    escala = torch.amp.GradScaler("cuda", enabled=amp["si"])
    juez = opt_j = escala_j = None
    if gan:
        juez = M.juez_para(net).to(disp)
        opt_j = torch.optim.Adam(juez.parameters(), lr=aj["lr_juez"], betas=(0.5, 0.999))
        escala_j = torch.amp.GradScaler("cuda", enabled=amp["si"])
        # primero sin juez: el generador aprende a acercarse a tu «después»; el juez entra después de al menos
        # 150 pasos de aprendizaje (con pocos pares por vuelta, contarlo en vueltas lo hacía entrar demasiado pronto)
        pasos_vuelta = math.ceil(len(entreno) / min(aj["lote"], len(entreno)))
        vueltas_sin_juez = max(3, int(aj["vueltas"] * aj["calentamiento"]), math.ceil(150 / pasos_vuelta))
        log(f"modelo de transformación: {M.parametros(net) / 1e6:.1f} M parámetros · juez desde la vuelta "
            f"{vueltas_sin_juez + 1}" + ("" if vueltas_sin_juez < aj["vueltas"] else " (no llega: pocas vueltas)"))
        if isinstance(juez, M.JuezDoble):
            log("dos jueces, como pix2pixHD: uno ve el detalle (tamaño completo) y otro la prenda entera (mitad), "
                f"y pareo de rasgos ×{aj['peso_rasgos']}: telas y franjas más nítidas")
    vuelta0, mejor, historial, lote = 0, float("-inf"), [], aj["lote"]
    ultima = dir_modelo / "ultima.pt"
    if reanudar and ultima.exists():
        datos = torch.load(ultima, map_location=disp, weights_only=True)
        if datos.get("tipo", "color") != aj["tipo"] or datos.get("arq", "unet5") != M.arq_de(net) \
                or int(datos.get("base", 0)) != net.base:
            raise RuntimeError("el entrenamiento guardado es de otro tipo de modelo; usa «Iniciar» para empezar de cero")
        net.load_state_dict(datos["estado"])
        if gan and "juez" in datos:
            try:
                juez.load_state_dict(datos["juez"])
                opt_j.load_state_dict(datos["opt_juez"])
            except (RuntimeError, ValueError, KeyError):
                log("el juez guardado es de la versión anterior (uno solo): sigo con los dos jueces nuevos")
        opt.load_state_dict(datos["opt"])
        if "escala" in datos and amp["si"] and datos["escala"]:
            escala.load_state_dict(datos["escala"])
        vuelta0, mejor, historial = datos["vuelta"] + 1, datos["mejor"], list(datos["historial"])
        lote = datos.get("lote", lote)
        if not all(torch.isfinite(q).all() for q in net.parameters()):
            log("la vuelta guardada tiene valores inválidos (nan): empiezo de cero en precisión completa")
            net.load_state_dict(M.crear(aj["tipo"], net.base, M.arq_de(net)).to(disp).state_dict())
            opt.state.clear()
            vuelta0, mejor, historial = 0, float("-inf"), []
            if gan:
                juez.load_state_dict(M.juez_para(net).to(disp).state_dict())
                opt_j.state.clear()
        else:
            log(f"reanudando desde la vuelta {vuelta0} (mejor hasta ahora: {mejor:.2f} %)")
    import warnings
    # el juez descansa las primeras vueltas: PyTorch avisa que su tasa avanza sin pasos; es a propósito
    warnings.filterwarnings("ignore", message="Detected call of `lr_scheduler.step()` before")
    if aj["decaimiento"] == "lineal":  # como en tu proyecto anterior: fija la 1.ª mitad, baja en línea la 2.ª
        mitad = max(1, aj["vueltas"] // 2)
        factor = lambda e: max(0.0, 1.0 - (e - mitad) / float(aj["vueltas"] - mitad + 1)) if e >= mitad else 1.0  # noqa: E731
        sched = torch.optim.lr_scheduler.LambdaLR(opt, factor)
        sched_j = torch.optim.lr_scheduler.LambdaLR(opt_j, factor) if gan else None
    else:
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, aj["vueltas"]), eta_min=aj["lr"] * 0.05)
        sched_j = None
    for _ in range(vuelta0):
        sched.step()
        if sched_j:
            sched_j.step()

    ds = _Pares(carpeta / "preparados", entreno, aj["espejo"], aj["giros"], True, leves=aj["aumentos_leves"])
    ds_prueba = _Pares(carpeta / "preparados", prueba, False, False, False)
    # unos pares de entrenamiento sin aumentos: si aquí sube y en los reservados no, el modelo memoriza
    ds_vistos = _Pares(carpeta / "preparados", entreno[:: max(1, len(entreno) // 8)][:8], False, False, False)
    if aj["aumentos_leves"]:
        log("aumentos leves: giro ±5°, escala ±5 %, desplazamiento ±3 %, brillo ±10 % (iguales en antes y después)")
    if con_figura:
        log(f"recortado a la figura en {sum(1 for e in buenos if e.get('figura'))} de {len(buenos)} pares "
            "(como el modo «figura» de tu proyecto anterior)")
    if aj["limitar_silueta"]:
        # el margen se elige solo: el más chico que deja dentro casi todos tus cambios (≤ 5 % fuera).
        # Lo que quede fuera del límite el modelo no lo puede aprender.
        margenes = (0.04, 0.08, 0.12, 0.16, 0.20)
        fuera_n, total_n, lisos = [0.0] * len(margenes), 0.0, 0
        with torch.no_grad():
            for i in range(len(ds_vistos)):
                t = ds_vistos[i][None].to(disp)
                ref, liso = M.fondo(t[:, :3])
                lisos += int(bool(liso.any()) or float(t[:, 7].min()) >= 0)
                z = zona_cambio(t[:, :3], t[:, 3:6], aj["umbral_cambio"]) * t[:, 6:7]
                total_n += float(z.sum())
                for k, mg in enumerate(margenes):
                    fuera_n[k] += float((z * (1 - M.limite_silueta(t[:, :3], t[:, 7:8], mg))).sum())
        pcts = [100 * f / max(1.0, total_n) for f in fuera_n]
        detalle = " · ".join(f"{mg * 100:.0f} %: {p_:.1f} % fuera" for mg, p_ in zip(margenes, pcts))
        elegido = next((mg for mg, p_ in zip(margenes, pcts) if p_ <= 5), None)
        if elegido is None and pcts[-1] <= 10:
            elegido = margenes[-1]
        if elegido is None:
            aj["limitar_silueta"] = False
            log(f"silueta: tus cambios se salen mucho del contorno de la persona ({detalle}); "
                "no limito el cambio a la silueta para no cortar tu edición")
        else:
            aj["margen_silueta"] = elegido
            log(f"cambios delimitados a la silueta con margen {elegido * 100:.0f} % (elegido solo: {detalle}) · "
                f"persona ubicada en {lisos} de {len(ds_vistos)} pares de muestra · el fondo lejano no se toca")
    if aj["silueta"]:
        log("silueta: el contorno del cuerpo debe coincidir con tu «después» (en fotos con fondo liso)")
    if aj["peso_cambio"]:
        log(f"las zonas que cambias pesan {1 + aj['peso_cambio']:.0f} veces más; el parecido se mide en esas zonas")

    # copia promediada (EMA), como en tu proyecto anterior: es la que se mide, se guarda y viaja al teléfono
    ema_net = None
    if aj["ema"]:
        import copy
        ema_net = copy.deepcopy(net).eval()
        for q in ema_net.parameters():
            q.requires_grad_(False)
        if reanudar and ultima.exists():
            d_ema = torch.load(ultima, map_location=disp, weights_only=True).get("ema")
            if d_ema and all(torch.isfinite(q).all() for q in d_ema.values() if q.is_floating_point()):
                ema_net.load_state_dict(d_ema)
    pasos_ema = [0]

    def actualizar_ema():
        if ema_net is None:
            return
        pasos_ema[0] += 1
        dec = min(aj["ema"], (1 + pasos_ema[0]) / (10 + pasos_ema[0]))
        with torch.no_grad():
            for pe, pn in zip(ema_net.parameters(), net.parameters()):
                pe.mul_(dec).add_(pn.detach(), alpha=1 - dec)
    forzar_oom = os.environ.get("NITIDO_FORZAR_OOM") == "1"
    # prueba: los primeros 10 pasos dan nan (solo con media precisión) para comprobar el cambio a FP32
    forzar_nan = 10 if (os.environ.get("NITIDO_FORZAR_NAN") == "1" and amp["si"]) else 0

    cargadores = {}

    def cargador(n):
        # se crea una vez por tamaño de lote y se reusa: abrir los procesos lectores cada vuelta costaba ~2 s
        if n not in cargadores:
            trabajadores = min(2, os.cpu_count() or 1)
            cargadores[n] = DataLoader(ds, batch_size=min(n, len(ds)), shuffle=True, drop_last=False,
                                       num_workers=trabajadores, persistent_workers=trabajadores > 0, pin_memory=cuda)
        return cargadores[n]

    corte = [0]  # 🌀 por etapas: vuelta en que empieza la 2.ª etapa (0 = sin etapas)

    def guardar_ultima(v):
        extra = {"opt": opt.state_dict(), "escala": escala.state_dict(), "vuelta": v,
                 "mejor": mejor, "historial": historial, "lote": lote, "lado": aj["lado"], "figura": con_figura,
                 "corte": corte[0]}
        if gan:
            extra.update(juez=juez.state_dict(), opt_juez=opt_j.state_dict())
        if ema_net is not None:
            extra["ema"] = ema_net.state_dict()
        M.guardar(ultima, net, extra)

    def revisar_ordenes(v):
        """True = seguir; False = detener. Pausar guarda y espera."""
        try:
            o = ordenes.get_nowait()
        except queue.Empty:
            return True
        if o == "detener":
            return False
        if o == "pausar":
            guardar_ultima(v - 1)
            salida.put({"tipo": "estado", "estado": "pausado"})
            log("pausado: se guardó la última vuelta completa")
            while True:
                o = ordenes.get()
                if o == "reanudar":
                    salida.put({"tipo": "estado", "estado": "entrenando"})
                    log("reanudado")
                    return True
                if o == "detener":
                    return False
        return True

    def a_fp32():
        nonlocal escala, escala_j
        amp["si"] = False
        escala = torch.amp.GradScaler("cuda", enabled=False)
        if gan:
            escala_j = torch.amp.GradScaler("cuda", enabled=False)
        log("cambio a precisión completa (FP32): la media precisión daba valores inválidos")

    def modelo_valido():
        return all(torch.isfinite(q).all() for q in net.parameters())

    invalidos = 0
    salida.put({"tipo": "estado", "estado": "entrenando"})
    t_inicio = time.time()
    v = vuelta0
    # 🌀 por etapas: primero solo la forma, luego forma y sombras (como tu plan «⭐ Silueta por etapas»)
    por_etapas = (deforma and aj["etapas"]) or cascada
    corte[0] = int(aj["vueltas"] * aj["etapa1"]) if por_etapas else 0
    if por_etapas and reanudar and (dir_modelo / "ultima.pt").exists():
        corte[0] = int(torch.load(dir_modelo / "ultima.pt", map_location="cpu", weights_only=True).get("corte", corte[0]))
    if cascada:
        log(f"plan «forma y luego color»: hasta la vuelta {corte[0]} 🌀 solo estira o mueve tu foto real; después "
            "una segunda red pinta color y tela sobre la foto ya estirada (la forma queda fija)")
    if deforma:
        log("🌀 deformación: mueve los píxeles reales (hasta ±{:.0f} % de media foto) y suma color (hasta ±{:.0f} %)"
            .format(aj["max_desp"] * 100, aj["max_color"] * 100)
            + (f" · por etapas: hasta la vuelta {corte[0]} solo la forma" if corte[0] else ""))
    sin_mejora = 0
    while v < aj["vueltas"]:
        if cascada:
            fase = 1 if v < corte[0] else 2
            if int(net.fase) != fase:
                net.poner_fase(fase)
                if ema_net is not None:
                    ema_net.fase.fill_(fase)
            elif v == vuelta0:
                net.poner_fase(fase)
            aj["peso_juez"] = AJUSTES_TIPO["forma_color"]["peso_juez"] if fase == 1 else aj["peso_juez_fase2"]
            if v == corte[0] and v > vuelta0:
                log("2.ª fase: la forma queda fija; ahora la red de color pinta color y tela sobre la foto estirada")
        if deforma:
            etapa1 = v < corte[0]
            lims = (min(0.08, aj["max_desp"]), 0.0) if etapa1 else (aj["max_desp"], aj["max_color"])
            net.poner_limites(*lims)
            if ema_net is not None:
                ema_net.poner_limites(*lims)
            if corte[0] and v == corte[0] and v > vuelta0:
                log("2.ª etapa: ahora también sombras y color (sigue la misma red, como en tu plan)")
        net.train()
        con_juez = gan and v >= vueltas_sin_juez
        if gan and v == vueltas_sin_juez and v > vuelta0:
            log("entra el juez: ahora también aprende a dibujar texturas creíbles")
        n_batches = math.ceil(len(ds) / min(lote, len(ds)))
        try:
            for b, t in enumerate(cargador(lote)):
                if not revisar_ordenes(v):
                    guardar_ultima(v - 1)
                    salida.put({"tipo": "fin", "motivo": "detenido", "mejor": mejor})
                    return
                t = t.to(disp, non_blocking=True)
                x, objetivo = torch.cat([t[:, :3], t[:, 6:7]], 1), t[:, 3:6]
                m, pers = t[:, 6:7], t[:, 7:8]
                if forzar_oom and cuda:
                    forzar_oom = False
                    raise torch.cuda.OutOfMemoryError("prueba: memoria de video llena (simulada)")
                if forzar_oom and not cuda:
                    forzar_oom = False
                    raise MemoryError("prueba: memoria llena (simulada)")
                with torch.autocast("cuda", dtype=torch.float16, enabled=amp["si"]):
                    # sin recortar a 0–1 aquí: el recorte frena el aprendizaje (solo se recorta al aplicar)
                    # L1 + MSE: el MSE saca al modelo de «no cambiar nada» mucho más rápido que L1 solo
                    lim = M.limite_silueta(x[:, :3], pers, aj["margen_silueta"]) if aj["limitar_silueta"] else None
                    pred, partes = M.predecir(net, x, lim)
                    if aj["peso_cambio"]:
                        w = (1 + aj["peso_cambio"] * zona_cambio(x[:, :3], objetivo, aj["umbral_cambio"])) * m
                        err, n = (pred - objetivo) * w, (w.sum() * 3).clamp(min=1)
                    else:
                        err, n = (pred - objetivo) * m, (m.sum() * 3).clamp(min=1)
                    # con juez, poco MSE: mucho empuja hacia un «promedio» borroso, pero algo evita volver a
                    # atorarse en «no cambiar nada»
                    peso_mse = aj["peso_mse_juez"] if con_juez else aj["peso_mse"]
                    perdida = err.abs().sum() / n
                    if peso_mse:
                        perdida = perdida + peso_mse * (err ** 2).sum() / n
                    if aj["silueta"]:
                        perdida = perdida + aj["silueta"] * perdida_silueta(pred, objetivo, x[:, :3], m)
                    if partes is not None:  # 🌀: movimiento suave, poco color y el interior se mueve parejo
                        flujo, color = partes
                        perdida = perdida + aj["suavidad"] * _suavidad(flujo) + aj["peso_color"] * color.abs().mean()
                        if aj["interior"]:
                            dentro = M.interior_cuerpo(x[:, :3], pers, aj["banda"])
                            if dentro is not None:
                                perdida = perdida + aj["interior"] * _rigidez(flujo, dentro)
                    # el relleno (lo que se agregó para hacer la foto cuadrada) no se toca: ahí la corrección
                    # debe ser cero. Así no inventa cosas en el relleno que luego se cuelen a la orilla de la foto
                    fuera = 1 - m
                    if float(fuera.sum()) > 0:
                        perdida = perdida + ((pred - x[:, :3]).abs() * fuera).sum() / (fuera.sum() * 3)
                    if con_juez:
                        # en el relleno, la foto falsa lleva lo mismo que la real: el juez solo juzga la foto
                        falsa = pred * m + objetivo * (1 - m)
                        perdida = perdida + perdida_juez_generador(juez, x, falsa, objetivo, aj)
                if forzar_nan:
                    forzar_nan -= 1
                    perdida = perdida * float("nan")
                if not torch.isfinite(perdida):
                    invalidos += 1
                    opt.zero_grad(set_to_none=True)
                    if invalidos == 1:
                        log("paso con valores inválidos (nan): se salta sin tocar el modelo")
                    if invalidos >= 10:
                        if amp["si"]:
                            a_fp32()
                            invalidos = 0
                        else:
                            raise RuntimeError("el entrenamiento da valores inválidos incluso en precisión completa; "
                                               "prueba un tamaño de modelo más chico en Ajustes avanzados")
                    continue
                invalidos = 0
                opt.zero_grad(set_to_none=True)
                escala.scale(perdida).backward()
                # recortar el tamaño de cada ajuste evita que el modelo «se apague» de golpe a mitad del entrenamiento
                escala.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(net.parameters(), aj["recorte"])
                escala.step(opt)
                escala.update()
                actualizar_ema()
                if con_juez:  # el juez aprende después del generador (si no, se cruzan los cálculos)
                    with torch.autocast("cuda", dtype=torch.float16, enabled=amp["si"]):
                        perdida_j = perdida_juez(juez, x, objetivo, falsa.detach())
                    opt_j.zero_grad(set_to_none=True)
                    escala_j.scale(perdida_j).backward()
                    escala_j.step(opt_j)
                    escala_j.update()
                    for prm in juez.parameters():
                        prm.grad = None
                hechos = (v - vuelta0) * n_batches + b + 1
                total = (aj["vueltas"] - vuelta0) * n_batches
                eta = (time.time() - t_inicio) / hechos * (total - hechos)
                salida.put({"tipo": "progreso", "vuelta": v + 1, "vueltas": aj["vueltas"], "lote_n": b + 1,
                            "lotes": n_batches, "lote": lote, "eta_s": eta, "perdida": float(perdida)})
        except (torch.cuda.OutOfMemoryError, MemoryError):
            if cuda:
                torch.cuda.empty_cache()
            if lote <= 1:
                libre = f" (libres: {torch.cuda.mem_get_info()[0] / 1e9:.1f} GB)" if cuda else ""
                raise RuntimeError("no cabe ni con lote 1" + libre + ". Si acabas de correr la autoprueba u otro programa "
                                   "usa la tarjeta, cierra y vuelve a abrir el Entrenador; si no, baja el tamaño de "
                                   "trabajo en Entrenamiento › Ajustes avanzados")
            lote = max(1, lote // 2)
            log(f"memoria llena → bajo el lote a {lote} y repito la vuelta {v + 1}")
            salida.put({"tipo": "lote", "lote": lote})
            continue

        if not modelo_valido():
            log("el modelo quedó con valores inválidos en esta vuelta: vuelvo a la última vuelta buena")
            if amp["si"]:
                a_fp32()
            datos = torch.load(ultima, map_location=disp, weights_only=True) if ultima.exists() else None
            if datos and all(torch.isfinite(q).all() for q in datos["estado"].values() if q.is_floating_point()):
                net.load_state_dict(datos["estado"])
                opt.load_state_dict(datos["opt"])
                if gan and "juez" in datos:
                    juez.load_state_dict(datos["juez"])
                    opt_j.load_state_dict(datos["opt_juez"])
            else:  # no hay vuelta buena guardada: empieza otra vez desde cero
                net.load_state_dict(M.crear(aj["tipo"], net.base, M.arq_de(net)).to(disp).state_dict())
                opt.state.clear()
            continue

        if ema_net is not None and not all(torch.isfinite(q).all() for q in ema_net.parameters()):
            ema_net.load_state_dict(net.state_dict())
        # medir el parecido con los pares reservados (y con unos de entrenamiento, para el diagnóstico)
        net.eval()
        modelo_eval = ema_net if ema_net is not None else net

        def medir(conjunto, con_ejemplo=False):
            vals, ej = [], None
            with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16, enabled=amp["si"]):
                for i in range(len(conjunto)):
                    t = conjunto[i][None].to(disp)
                    x, objetivo, m = torch.cat([t[:, :3], t[:, 6:7]], 1), t[:, 3:6], t[:, 6:7]
                    lim = (M.limite_silueta(x[:, :3].float(), t[:, 7:8].float(), aj["margen_silueta"])
                           if aj["limitar_silueta"] else None)
                    pred = M.predecir(modelo_eval, x, lim)[0].clamp(0, 1)
                    if aj["peso_cambio"]:
                        m = m * zona_cambio(x[:, :3], objetivo, aj["umbral_cambio"])
                    p_i = parecido(pred, x[:, :3].float(), objetivo, m)
                    if p_i is not None and math.isfinite(p_i):
                        vals.append(p_i)
                    if con_ejemplo and ej is None:
                        # solo la foto, sin el relleno (el relleno nunca llega a tu foto final)
                        filas = torch.nonzero(t[0, 6].amax(1) > 0.5).flatten()
                        cols = torch.nonzero(t[0, 6].amax(0) > 0.5).flatten()
                        y0, y1 = (int(filas[0]), int(filas[-1]) + 1) if len(filas) else (0, t.shape[2])
                        x0, x1 = (int(cols[0]), int(cols[-1]) + 1) if len(cols) else (0, t.shape[3])
                        ej = tuple(z[:, y0:y1, x0:x1] for z in (x[0, :3].float(), objetivo[0], pred[0]))
            return (float(np.mean(vals)) if vals else 0.0), ej

        p, ejemplo = medir(ds_prueba, True)
        p_vistos, _ = medir(ds_vistos)
        historial.append(round(p, 3))
        es_mejor = p > mejor
        sin_mejora = 0 if es_mejor else sin_mejora + 1
        if es_mejor:
            mejor = p
            M.guardar(dir_modelo / "mejor.pt", modelo_eval, {"vuelta": v, "parecido": p, "lado": aj["lado"],
                                                             "figura": con_figura,
                                                             "limite_silueta": aj["limitar_silueta"],
                                                             "margen_silueta": aj["margen_silueta"],
                                                             "persona": con_persona})
        guardar_ultima(v)
        (dir_modelo / "historial.json").write_text(json.dumps({"parecido": historial, "mejor": mejor}), encoding="utf-8")
        sched.step()
        if sched_j:
            sched_j.step()
        salida.put({"tipo": "vuelta", "vuelta": v + 1, "parecido": p, "mejor": mejor, "es_mejor": es_mejor,
                    "historial": historial})
        salida.put({"tipo": "ejemplo", "vuelta": v + 1, "png": [_png(z) for z in ejemplo]})
        log(f"vuelta {v + 1}: parecido {p:.2f} %" + (" · nueva mejor, guardada" if es_mejor else f" (mejor {mejor:.2f} %)")
            + f" · en tus pares de entrenamiento: {p_vistos:.1f} %")
        v += 1
        # parada automática, como la «paciencia» de tu proyecto anterior
        if aj["paciencia"] and sin_mejora >= aj["paciencia"]:
            if (deforma or cascada) and v < corte[0]:
                corte[0] = v
                sin_mejora = 0
                log(f"la forma ya no mejora desde hace {aj['paciencia']} vueltas: paso a la 2.ª etapa")
            else:
                log(f"parada automática: {aj['paciencia']} vueltas sin mejorar en tus pares reservados · "
                    f"tu mejor modelo ({mejor:.2f} %) ya está guardado")
                break
    salida.put({"tipo": "fin", "motivo": "terminado", "mejor": mejor})
