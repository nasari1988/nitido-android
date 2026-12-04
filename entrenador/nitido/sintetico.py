"""Pares de prueba inventados para la autoprueba: un fondo con textura que NUNCA cambia y una
«persona» (figura) a la que el «después» le cambia el color, como en tus ediciones.
Incluye un par movido y girado, uno de otro tamaño y una foto sin pareja."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def _foto(rng, w, h):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    fondo = np.stack([0.45 + 0.25 * np.sin(x / (40 + 30 * rng.random()) + rng.random() * 6),
                      0.5 + 0.2 * np.cos(y / (35 + 30 * rng.random())),
                      0.55 + 0.15 * np.sin((x + y) / 60)], 2)
    fondo += rng.normal(0, 0.02, fondo.shape).astype(np.float32)
    for _ in range(40):  # detalles para que la alineación tenga de dónde agarrarse
        cx, cy, r = rng.integers(0, w), rng.integers(0, h), rng.integers(4, 18)
        cv2.circle(fondo, (int(cx), int(cy)), int(r), rng.random(3).tolist(), -1)
    persona = np.zeros((h, w), np.float32)
    cx, cy = int(w * rng.uniform(0.35, 0.65)), int(h * rng.uniform(0.45, 0.6))
    cv2.ellipse(persona, (cx, cy), (int(w * 0.12), int(h * 0.3)), 0, 0, 360, 1, -1)
    cv2.circle(persona, (cx, cy - int(h * 0.33)), int(h * 0.09), 1, -1)
    persona = cv2.GaussianBlur(persona, (0, 0), 1.5)
    piel = np.array([0.78, 0.6, 0.5], np.float32) * rng.uniform(0.85, 1.1)
    textura = rng.normal(0, 0.03, (h, w, 3)).astype(np.float32)
    antes = fondo * (1 - persona[..., None]) + (piel + textura) * persona[..., None]
    return np.clip(antes, 0, 1), persona


def editar(antes, persona):
    """«Mi edición» de prueba: la persona más cálida y luminosa; el fondo igual."""
    p = persona[..., None]
    cambio = antes * np.array([1.12, 1.02, 0.86], np.float32) + 0.04
    return np.clip(antes * (1 - p) + cambio * p, 0, 1)


def _u8(a):
    return (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)


def crear(carpeta, n=12, semilla=3):
    """Crea carpeta/antes y carpeta/despues. Devuelve los nombres especiales."""
    rng = np.random.default_rng(semilla)
    ca, cd = Path(carpeta) / "antes", Path(carpeta) / "despues"
    ca.mkdir(parents=True, exist_ok=True)
    cd.mkdir(parents=True, exist_ok=True)
    especiales = {"movida": "foto_03.jpg", "otro_tamano": "foto_05.jpg", "sin_pareja": "foto_99.jpg"}
    for i in range(n):
        w, h = (900, 600) if i % 3 else (600, 840)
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
