"""Preparación automática de pares (sin Qt, se puede usar desde hilos y procesos):
alinear el «después» sobre el «antes», reducir sin deformar y rellenar a cuadrado.

- Nunca se recorta: el relleno repite la orilla de la foto (no crea bordes) y queda marcado en una
  máscara (255 = foto, 0 = relleno o zona sin imagen tras alinear), que el modelo recibe y que el
  entrenamiento usa para no contar el relleno.
- Lo que no se puede alinear con seguridad se aparta, nunca se borra nada de tus carpetas.
"""
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 300_000_000
VERSION_PREPARACION = 4  # si cambia, se vuelve a preparar todo


# ---------- lectura ----------
def leer_rgb(ruta, lado_min=None):
    """Foto en RGB uint8 ya girada según EXIF. Con lado_min, los JPEG se decodifican reducidos (más rápido)."""
    with Image.open(ruta) as im:
        if lado_min and im.format == "JPEG":
            im.draft("RGB", (lado_min, lado_min))
        im = ImageOps.exif_transpose(im)
        return np.asarray(im.convert("RGB"))


def reducir(arr, lado):
    h, w = arr.shape[:2]
    s = lado / max(h, w)
    if abs(s - 1) < 1e-6:
        return arr.copy(), 1.0
    tam = (max(1, round(w * s)), max(1, round(h * s)))
    return cv2.resize(arr, tam, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC), s


def rellenar(arr, lado):
    """Centra en un cuadrado lado×lado repitiendo la orilla. Devuelve (imagen, (arriba, izquierda))."""
    h, w = arr.shape[:2]
    arriba, izq = (lado - h) // 2, (lado - w) // 2
    out = cv2.copyMakeBorder(arr, arriba, lado - h - arriba, izq, lado - w - izq, cv2.BORDER_REPLICATE)
    return out, (arriba, izq)


# ---------- alineación ----------
def alinear(antes, despues):
    """Lleva `despues` al marco de `antes` (mismo tamaño). Movimiento, giro leve y escala.
    Devuelve (despues_alineado, valido uint8 0/255, info) o (None, None, info) si no es seguro."""
    ga = cv2.cvtColor(antes, cv2.COLOR_RGB2GRAY)
    gd = cv2.cvtColor(despues, cv2.COLOR_RGB2GRAY)
    # igualar el contraste ayuda cuando la edición cambió mucho el tono
    ga, gd = cv2.equalizeHist(ga), cv2.equalizeHist(gd)
    orb = cv2.ORB_create(nfeatures=5000, fastThreshold=10)
    ka, da = orb.detectAndCompute(ga, None)
    kd, dd = orb.detectAndCompute(gd, None)
    info = {"puntos": 0, "inliers": 0}
    if da is None or dd is None or len(ka) < 20 or len(kd) < 20:
        return None, None, dict(info, motivo="la foto tiene muy pocos detalles para alinear")
    pares = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(dd, da, k=2)
    buenos = [m for m, *n in pares if n and m.distance < 0.75 * n[0].distance]
    info["puntos"] = len(buenos)
    if len(buenos) < 15:
        return None, None, dict(info, motivo="no encontré suficientes puntos en común")
    pd = np.float32([kd[m.queryIdx].pt for m in buenos])
    pa = np.float32([ka[m.trainIdx].pt for m in buenos])
    M, inl = cv2.estimateAffinePartial2D(pd, pa, method=cv2.RANSAC, ransacReprojThreshold=2.5,
                                         maxIters=5000, confidence=0.999)
    if M is None or inl is None:
        return None, None, dict(info, motivo="la alineación no converge")
    n_inl = int(inl.sum())
    info["inliers"] = n_inl
    escala = math.hypot(M[0, 0], M[1, 0])
    giro = math.degrees(math.atan2(M[1, 0], M[0, 0]))
    info.update(escala=round(escala, 4), giro=round(giro, 3), dx=round(float(M[0, 2]), 2), dy=round(float(M[1, 2]), 2))
    if n_inl < 12 or n_inl < 0.25 * len(buenos):
        return None, None, dict(info, motivo="los puntos en común no coinciden entre sí")
    if not (0.5 < escala < 2.0) or abs(giro) > 10:
        return None, None, dict(info, motivo=f"cambio demasiado grande (escala {escala:.2f}, giro {giro:.1f}°)")
    h, w = antes.shape[:2]
    identidad = abs(escala - 1) < 0.002 and abs(giro) < 0.05 and abs(M[0, 2]) < 0.5 and abs(M[1, 2]) < 0.5 \
        and despues.shape[:2] == antes.shape[:2]
    if identidad:
        info["corregido"] = False
        return despues.copy(), np.full((h, w), 255, np.uint8), info
    al = cv2.warpAffine(despues, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    val = cv2.warpAffine(np.full(despues.shape[:2], 255, np.uint8), M, (w, h), flags=cv2.INTER_NEAREST,
                         borderMode=cv2.BORDER_CONSTANT)
    val = cv2.erode(val, np.ones((3, 3), np.uint8))  # fuera la orilla interpolada
    if (val > 0).mean() < 0.6:
        return None, None, dict(info, motivo="tras alinear queda menos del 60 % de la foto en común")
    info["corregido"] = True
    return al, val, info


# ---------- un par ----------
# ---------- recorte a la figura (de tu proyecto anterior: modo «figura», margen 5 %) ----------
# Allá se quitaba el fondo con rembg; aquí no hace falta ningún modelo de terceros: en fotos de catálogo el fondo
# es liso, así que la figura es lo que se aparta del color de la orilla. Si el fondo no es liso, no se recorta.
TOL_FONDO = 28        # diferencia (0–255) que todavía cuenta como fondo
MARGEN_FIGURA = 0.06  # margen alrededor de la figura (fracción del lado mayor de la foto)


def figura(rgb):
    """Caja (x0, y0, x1, y1) de la figura en píxeles de `rgb`, o None (fondo no liso o no hay figura clara)."""
    h, w = rgb.shape[:2]
    s = 256 / max(h, w)
    chica = cv2.resize(rgb, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    chica = cv2.GaussianBlur(chica, (3, 3), 0).astype(np.int16)
    b = max(2, round(0.02 * max(chica.shape[:2])))
    orilla = np.concatenate([chica[:b].reshape(-1, 3), chica[-b:].reshape(-1, 3),
                             chica[:, :b].reshape(-1, 3), chica[:, -b:].reshape(-1, 3)])
    ref = np.median(orilla, 0)
    if (np.abs(orilla - ref).max(1) < TOL_FONDO).mean() < 0.8:
        return None
    cuerpo = (np.abs(chica - ref).max(2) >= TOL_FONDO).astype(np.uint8)
    cuerpo = cv2.morphologyEx(cuerpo, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    filas, cols = np.where(cuerpo.sum(1) >= 2)[0], np.where(cuerpo.sum(0) >= 2)[0]
    if len(filas) < 8 or len(cols) < 4:
        return None
    x0, x1, y0, y1 = cols[0] / s, (cols[-1] + 1) / s, filas[0] / s, (filas[-1] + 1) / s
    mg = MARGEN_FIGURA * max(h, w)
    x0, y0 = max(0, int(x0 - mg)), max(0, int(y0 - mg))
    x1, y1 = min(w, int(math.ceil(x1 + mg))), min(h, int(math.ceil(y1 + mg)))
    if (x1 - x0) * (y1 - y0) > 0.9 * w * h:
        return None  # casi toda la foto: no vale la pena recortar
    return x0, y0, x1, y1


def unir(c1, c2):
    if c1 is None or c2 is None:
        return c1 or c2
    return min(c1[0], c2[0]), min(c1[1], c2[1]), max(c1[2], c2[2]), max(c1[3], c2[3])


def firma(*rutas, extra=""):
    h = hashlib.sha1(f"{VERSION_PREPARACION}{extra}".encode())
    for r in rutas:
        st = Path(r).stat()
        h.update(f"{r}|{st.st_size}|{st.st_mtime_ns}".encode())
    return h.hexdigest()[:16]


def preparar_par(antes_ruta, despues_ruta, lado, destino, clave, det=None):
    """Prepara un par y guarda <clave>_a.png, <clave>_d.png y <clave>_m.png en `destino` (y <clave>_p.png,
    la persona del «antes», si hay detector de personas)."""
    info = {"nombre": Path(antes_ruta).name, "antes": str(antes_ruta), "despues": str(despues_ruta), "clave": clave}
    try:
        a_full = leer_rgb(antes_ruta, lado * 2)
        d_full = leer_rgb(despues_ruta, lado * 2)
    except (OSError, ValueError) as e:
        return dict(info, estado="apartado", detalle=f"no se pudo abrir: {e}")
    # se alinea al doble del tamaño de trabajo: si luego se recorta a la figura, aún queda detalle
    a, s_a = reducir(a_full, lado * 2)
    d, _ = reducir(d_full, lado * 2)
    d_al, valido, al = alinear(a, d)
    info["alineacion"] = al
    if d_al is None:
        return dict(info, estado="apartado", detalle=al["motivo"])
    # donde no hay imagen tras alinear, se pone el «antes» (no cuenta: la máscara vale 0)
    d_al = np.where(valido[..., None] > 0, d_al, a)
    mov = 0.0  # cuánto se movió el centro de la foto, en píxeles de la foto original
    if al.get("corregido"):
        cx, cy = a.shape[1] / 2, a.shape[0] / 2
        ang, esc = math.radians(al["giro"]), al["escala"]
        px = esc * (math.cos(ang) * cx - math.sin(ang) * cy) + al["dx"]
        py = esc * (math.sin(ang) * cx + math.cos(ang) * cy) + al["dy"]
        mov = math.hypot(px - cx, py - cy) / max(s_a, 1e-6)
    pers = None
    if det is not None:  # MediaPipe: funciona con cualquier fondo
        from . import persona
        pers = det.persona(a)
        caja = unir(persona.caja(pers, MARGEN_FIGURA), persona.caja(det.persona(d_al), MARGEN_FIGURA))
    else:  # fondo liso
        caja = unir(figura(a), figura(d_al))  # la figura del antes y la del después, para que quepan las dos
    info["figura"] = None
    info["persona"] = pers is not None and float((pers > 0.5).mean()) > 0.01
    if caja:
        x0, y0, x1, y1 = caja
        info["figura"] = [round(x0 / a.shape[1], 4), round(y0 / a.shape[0], 4),
                          round(x1 / a.shape[1], 4), round(y1 / a.shape[0], 4)]
        a, d_al, valido = a[y0:y1, x0:x1], d_al[y0:y1, x0:x1], valido[y0:y1, x0:x1]
        if pers is not None:
            pers = pers[y0:y1, x0:x1]
    a, _ = reducir(a, lado)
    d_al, _ = reducir(d_al, lado)
    valido = cv2.resize(valido, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_NEAREST)
    a_c, (arriba, izq) = rellenar(a, lado)
    d_c, _ = rellenar(d_al, lado)
    m = np.zeros((lado, lado), np.uint8)
    m[arriba:arriba + a.shape[0], izq:izq + a.shape[1]] = valido
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    guardar = [("a", a_c), ("d", d_c), ("m", m)]
    if info["persona"]:
        pm = np.zeros((lado, lado), np.uint8)
        pm[arriba:arriba + a.shape[0], izq:izq + a.shape[1]] = (
            cv2.resize(pers, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_LINEAR) * 255 + 0.5).astype(np.uint8)
        guardar.append(("p", pm))
    for sufijo, arr in guardar:
        Image.fromarray(arr).save(destino / f"{clave}_{sufijo}.png", compress_level=1)
    tam_orig = a_full.shape[1], a_full.shape[0]
    distinto = a_full.shape[:2] != d_full.shape[:2]
    if al.get("corregido") or distinto:
        detalle = (f"corregido solo: {mov:.0f} px" if mov >= 1 else "corregido solo: ajuste fino") + \
            (f", giro {al['giro']:.1f}°" if abs(al["giro"]) >= 0.1 else "") \
            + (", tamaño igualado" if distinto or abs(al["escala"] - 1) >= 0.01 else "")
        if not al.get("corregido"):
            detalle = "tamaño igualado solo"
        return dict(info, estado="corregido", detalle=detalle + (" · recortado a la figura" if caja else ""),
                    tam=tam_orig)
    return dict(info, estado="ok", detalle="alineado" + (" · recortado a la figura" if caja else ""), tam=tam_orig)


# ---------- todos ----------
def reserva(claves):
    """Pares apartados para medir el parecido: 1 de cada 10 (al menos 1 si hay 2 o más)."""
    claves = sorted(claves)
    if len(claves) >= 10:
        return set(claves[::10])
    return {claves[-1]} if len(claves) >= 2 else set()


def preparar_todo(carpeta_proyecto, pares, lado, avisar=None, cancelado=lambda: False):
    """pares: [(nombre, ruta_antes, ruta_despues)]. Reusa lo ya preparado si no cambió.
    Guarda preparados/indice.json y lo devuelve."""
    base = Path(carpeta_proyecto) / "preparados"
    base.mkdir(parents=True, exist_ok=True)
    ruta_indice = base / "indice.json"
    viejo = {}
    try:
        v = json.loads(ruta_indice.read_text(encoding="utf-8"))
        if v.get("lado") == lado:
            viejo = {e["firma"]: e for e in v.get("pares", [])}
    except (OSError, ValueError):
        pass
    salida = []
    from . import persona
    motivo = []
    det = persona.abrir(motivo.append)  # None si no se puede: se sigue con el método de fondo liso
    try:
        for i, (nombre, a, d) in enumerate(pares):
            if cancelado():
                break
            f = firma(a, d, extra="mediapipe" if det else "")
            clave = f"p{f}"
            e = viejo.get(f)
            reusar = e is not None and (e["estado"] == "apartado" or (base / f"{clave}_m.png").exists())
            if not reusar:
                e = preparar_par(a, d, lado, base, clave, det)
                e["firma"] = f
            salida.append(e)
            if avisar:
                avisar(i + 1, len(pares), e)
    finally:
        if det is not None:
            det.cerrar()
    buenos = [e["clave"] for e in salida if e["estado"] != "apartado"]
    res = reserva(buenos)
    for e in salida:
        e["reservado"] = e["clave"] in res
    con_figura = sum(1 for e in salida if e.get("figura"))
    buenos_n = max(1, len(buenos))
    # el modelo trabaja recortado a la figura si la mayoría de tus fotos tienen fondo liso
    indice = {"lado": lado, "version": VERSION_PREPARACION, "figura": con_figura * 2 > buenos_n,
              "con_figura": con_figura, "pares": salida,
              "detector": "mediapipe" if det is not None else ("fondo liso · " + " ".join(motivo)[-300:])}
    tmp = ruta_indice.with_suffix(".tmp")
    tmp.write_text(json.dumps(indice, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ruta_indice)
    usados = {e["clave"] for e in salida}
    for f in base.glob("p*_?.png"):  # limpia lo que ya no se usa
        if f.name.rsplit("_", 1)[0] not in usados:
            f.unlink(missing_ok=True)
    return indice


def entrada_modelo(rgb, lado):
    """Foto RGB uint8 → (entrada 4×lado×lado float32 [0,1], (arriba, izquierda, alto, ancho) de la foto).
    Si hay que recortar a la figura, recorta antes de llamar aquí (ver aplicar.py)."""
    r, _ = reducir(rgb, lado)
    c, (arriba, izq) = rellenar(r, lado)
    m = np.zeros((lado, lado, 1), np.float32)
    m[arriba:arriba + r.shape[0], izq:izq + r.shape[1]] = 1
    x = np.concatenate([c.astype(np.float32) / 255, m], axis=2).transpose(2, 0, 1)
    return np.ascontiguousarray(x), (arriba, izq, r.shape[0], r.shape[1])
