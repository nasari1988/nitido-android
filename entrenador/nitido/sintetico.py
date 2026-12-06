"""Pares de prueba inventados para la autoprueba: un fondo con textura que NUNCA cambia y una
«persona» (figura). Dos tipos de cambio:
  - color: el «después» le cambia el tono a la persona;
  - ropa: la persona lleva un vestido rojo liso y en el «después» viste ropa deportiva azul con franjas
    blancas (contenido nuevo), con poses distintas en cada foto.
Incluye un par movido y girado, uno de otro tamaño y una foto sin pareja."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def _foto(rng, w, h, con_persona=True):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    fondo = np.stack([0.45 + 0.25 * np.sin(x / (40 + 30 * rng.random()) + rng.random() * 6),
                      0.5 + 0.2 * np.cos(y / (35 + 30 * rng.random())),
                      0.55 + 0.15 * np.sin((x + y) / 60)], 2)
    fondo += rng.normal(0, 0.02, fondo.shape).astype(np.float32)
    for _ in range(40):  # detalles para que la alineación tenga de dónde agarrarse
        cx, cy, r = rng.integers(0, w), rng.integers(0, h), rng.integers(4, 18)
        cv2.circle(fondo, (int(cx), int(cy)), int(r), rng.random(3).tolist(), -1)
    persona = np.zeros((h, w), np.float32)
    if not con_persona:
        return np.clip(fondo, 0, 1), persona
    cx, cy = int(w * rng.uniform(0.35, 0.65)), int(h * rng.uniform(0.45, 0.6))
    cv2.ellipse(persona, (cx, cy), (int(w * 0.12), int(h * 0.3)), 0, 0, 360, 1, -1)
    cv2.circle(persona, (cx, cy - int(h * 0.33)), int(h * 0.09), 1, -1)
    persona = cv2.GaussianBlur(persona, (0, 0), 1.5)
    piel = np.array([0.78, 0.6, 0.5], np.float32) * rng.uniform(0.85, 1.1)
    textura = rng.normal(0, 0.03, (h, w, 3)).astype(np.float32)
    antes = fondo * (1 - persona[..., None]) + (piel + textura) * persona[..., None]
    return np.clip(antes, 0, 1), persona


def _ropa(rng, w, h):
    """Máscara del vestido (cuerpo sin cabeza), con pose al azar: posición, tamaño e inclinación."""
    m = np.zeros((h, w), np.float32)
    cx, cy = int(w * rng.uniform(0.3, 0.7)), int(h * rng.uniform(0.5, 0.62))
    ang = float(rng.uniform(-25, 25))
    ax, ay = int(w * rng.uniform(0.09, 0.15)), int(h * rng.uniform(0.2, 0.3))
    cv2.ellipse(m, (cx, cy), (ax, ay), ang, 0, 360, 1, -1)
    cabeza = (int(cx + np.sin(np.radians(ang)) * ay * 1.15), int(cy - np.cos(np.radians(ang)) * ay * 1.15))
    return cv2.GaussianBlur(m, (0, 0), 1.2), cabeza, ang, (cx, cy)


def _foto_ropa(rng, w, h):
    antes, _ = _foto(rng, w, h, con_persona=False)  # mismo tipo de fondo con detalles
    ropa, cabeza, ang, centro = _ropa(rng, w, h)
    cara = np.zeros((h, w), np.float32)
    cv2.circle(cara, cabeza, int(h * 0.08), 1, -1)
    cara = cv2.GaussianBlur(cara, (0, 0), 1.2)
    piel = np.array([0.8, 0.62, 0.52], np.float32)
    antes = antes * (1 - cara[..., None]) + piel * cara[..., None]
    rojo = np.array([0.78, 0.12, 0.14], np.float32) + rng.normal(0, 0.02, (h, w, 3)).astype(np.float32)
    antes = antes * (1 - ropa[..., None]) + rojo * ropa[..., None]
    # el «después»: ropa deportiva azul con franjas blancas que siguen la inclinación del cuerpo
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    a = np.radians(ang)
    eje = (x - centro[0]) * np.sin(a) + (y - centro[1]) * np.cos(a)
    franjas = ((eje / (h * 0.045)) % 2 < 0.45).astype(np.float32)
    azul = np.array([0.1, 0.18, 0.45], np.float32)
    deportiva = azul * (1 - franjas[..., None]) + np.array([0.95, 0.95, 0.95], np.float32) * franjas[..., None]
    despues = antes * (1 - ropa[..., None]) + deportiva * ropa[..., None]
    return np.clip(antes, 0, 1), np.clip(despues, 0, 1), ropa


def editar(antes, persona):
    """«Mi edición» de prueba: la persona más cálida y luminosa; el fondo igual."""
    p = persona[..., None]
    cambio = antes * np.array([1.12, 1.02, 0.86], np.float32) + 0.04
    return np.clip(antes * (1 - p) + cambio * p, 0, 1)


def _u8(a):
    return (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)


def crear(carpeta, n=12, semilla=3, tipo="color"):
    """Crea carpeta/antes y carpeta/despues. Devuelve los nombres especiales."""
    rng = np.random.default_rng(semilla)
    ca, cd = Path(carpeta) / "antes", Path(carpeta) / "despues"
    ca.mkdir(parents=True, exist_ok=True)
    cd.mkdir(parents=True, exist_ok=True)
    especiales = {"movida": "foto_03.jpg", "otro_tamano": "foto_05.jpg", "sin_pareja": "foto_99.jpg"}
    for i in range(n):
        w, h = (900, 600) if i % 3 else (600, 840)
        if tipo == "ropa":
            antes, despues, _ = _foto_ropa(rng, w, h)
            despues = _u8(despues)
        else:
            antes, persona = _foto(rng, w, h)
            despues = _u8(editar(antes, persona))
        nombre = f"foto_{i:02d}.jpg"
        if nombre == especiales["movida"]:
            M = cv2.getRotationMatrix2D((w / 2, h / 2), 0.6, 1.0)
            M[:, 2] += (9, -4)
            despues = cv2.warpAffine(despues, M, (w, h), borderMode=cv2.BORDER_REFLECT)
        if nombre == especiales["otro_tamano"]:
            despues = cv2.resize(despues, (int(w * 0.8), int(h * 0.8)), interpolation=cv2.INTER_AREA)
        Image.fromarray(_u8(antes)).save(ca / nombre, quality=95)
        Image.fromarray(despues).save(cd / nombre, quality=95)
    antes, _ = _foto(rng, 900, 600)
    Image.fromarray(_u8(antes)).save(ca / especiales["sin_pareja"], quality=95)
    return especiales


def foto_de_prueba(semilla=101, w=1200, h=800):
    """(antes uint8, objetivo uint8, persona 0–1) para medir el modelo ya entrenado."""
    rng = np.random.default_rng(semilla)
    antes, persona = _foto(rng, w, h)
    return _u8(antes), _u8(editar(antes, persona)), persona


def foto_de_prueba_ropa(semilla=101, w=900, h=1200):
    """(antes uint8, objetivo uint8, máscara de la ropa 0–1) para medir el modelo de transformación."""
    rng = np.random.default_rng(semilla)
    antes, despues, ropa = _foto_ropa(rng, w, h)
    return _u8(antes), _u8(despues), ropa
