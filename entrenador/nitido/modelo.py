"""El modelo «Mi edición»: una U-Net chica que solo usa operaciones que la NPU hace bien
(convoluciones, ReLU, cambio de tamaño bilineal, concatenar, sumar, promedio global).

Entrada: 1×4×L×L = foto rellenada a cuadrado (RGB 0–1) + máscara (1 = foto, 0 = relleno).
Salida:  1×3×L×L = la CORRECCIÓN (cuánto sube o baja cada color). La app la agranda y la suma a la
foto original a resolución completa, así nada pierde nitidez.
"""
import torch
import torch.nn.functional as F
from torch import nn


def _bloque(ci, co):
    return nn.Sequential(nn.Conv2d(ci, co, 3, padding=1), nn.ReLU(inplace=True),
                         nn.Conv2d(co, co, 3, padding=1), nn.ReLU(inplace=True))


def _bajar(ci, co):
    return nn.Sequential(nn.Conv2d(ci, co, 3, stride=2, padding=1), nn.ReLU(inplace=True))


class MiEdicion(nn.Module):
    def __init__(self, base=24):
        super().__init__()
        c1, c2, c3, c4 = base, base * 2, base * 3, base * 4
        self.base = base
        self.e1 = _bloque(4, c1)
        self.d1 = _bajar(c1, c2)
        self.e2 = _bloque(c2, c2)
        self.d2 = _bajar(c2, c3)
        self.e3 = _bloque(c3, c3)
        self.d3 = _bajar(c3, c4)
        self.e4 = _bloque(c4, c4)
        self.global_ = nn.Sequential(nn.Conv2d(c4, c4, 1), nn.ReLU(inplace=True))  # tono general de la foto
        self.u3 = _bloque(c4 + c3, c3)
        self.u2 = _bloque(c3 + c2, c2)
        self.u1 = _bloque(c2 + c1, c1)
        self.salida = nn.Conv2d(c1, 3, 1)
        nn.init.normal_(self.salida.weight, std=1e-3)  # empieza casi sin cambiar nada
        nn.init.zeros_(self.salida.bias)

    @staticmethod
    def _subir(x, como):
        # factor fijo ×2 (no el tamaño leído del tensor): así el ONNX no lleva Shape/Slice, que la NPU no quiere.
        # El lado de trabajo siempre es múltiplo de 8, así que los tamaños cuadran.
        return F.interpolate(x, scale_factor=2.0, mode="bilinear", align_corners=False)

    def forward(self, x):
        f1 = self.e1(x)
        f2 = self.e2(self.d1(f1))
        f3 = self.e3(self.d2(f2))
        f4 = self.e4(self.d3(f3))
        f4 = f4 + self.global_(F.adaptive_avg_pool2d(f4, 1))
        y = self.u3(torch.cat([self._subir(f4, f3), f3], 1))
        y = self.u2(torch.cat([self._subir(y, f2), f2], 1))
        y = self.u1(torch.cat([self._subir(y, f1), f1], 1))
        return self.salida(y)


class Transformacion(nn.Module):
    """Generador «pix2pix» para cambiar contenido (por ejemplo, la ropa), entrenado desde cero.
    Más hondo y ancho que MiEdicion (baja hasta 1/16 del tamaño) para poder dibujar formas nuevas.
    Mismas reglas para la NPU: convoluciones, ReLU, cambio de tamaño bilineal ×2, concatenar, sumar y
    promedio global; sin InstanceNorm. Entrega la diferencia sobre la foto, así lo que no cambia se queda."""

    def __init__(self, base=32):
        super().__init__()
        c = [base, base * 2, base * 4, base * 8, base * 8]
        self.base = base
        self.e1 = _bloque(4, c[0])
        self.d1, self.e2 = _bajar(c[0], c[1]), _bloque(c[1], c[1])
        self.d2, self.e3 = _bajar(c[1], c[2]), _bloque(c[2], c[2])
        self.d3, self.e4 = _bajar(c[2], c[3]), _bloque(c[3], c[3])
        self.d4, self.e5 = _bajar(c[3], c[4]), _bloque(c[4], c[4])
        self.global_ = nn.Sequential(nn.Conv2d(c[4], c[4], 1), nn.ReLU(inplace=True))
        self.u4 = _bloque(c[4] + c[3], c[3])
        self.u3 = _bloque(c[3] + c[2], c[2])
        self.u2 = _bloque(c[2] + c[1], c[1])
        self.u1 = _bloque(c[1] + c[0], c[0])
        self.salida = nn.Conv2d(c[0], 3, 1)
        nn.init.normal_(self.salida.weight, std=1e-3)
        nn.init.zeros_(self.salida.bias)

    def forward(self, x):
        s = MiEdicion._subir
        f1 = self.e1(x)
        f2 = self.e2(self.d1(f1))
        f3 = self.e3(self.d2(f2))
        f4 = self.e4(self.d3(f3))
        f5 = self.e5(self.d4(f4))
        f5 = f5 + self.global_(F.adaptive_avg_pool2d(f5, 1))
        y = self.u4(torch.cat([s(f5, f4), f4], 1))
        y = self.u3(torch.cat([s(y, f3), f3], 1))
        y = self.u2(torch.cat([s(y, f2), f2], 1))
        y = self.u1(torch.cat([s(y, f1), f1], 1))
        return self.salida(y)


class Juez(nn.Module):
    """Discriminador PatchGAN: mira la foto por partes (de ~70 px) y dice si cada parte parece un «después»
    real. Solo existe durante el entrenamiento en la PC; nunca va al teléfono."""

    def __init__(self, base=48):
        super().__init__()
        sn = nn.utils.spectral_norm  # mantiene al juez estable con pocos datos
        c = [base, base * 2, base * 4, base * 8]
        self.red = nn.Sequential(
            sn(nn.Conv2d(7, c[0], 4, 2, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[0], c[1], 4, 2, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[1], c[2], 4, 2, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[2], c[3], 4, 1, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[3], 1, 4, 1, 1)))

    def forward(self, antes_y_mascara, despues):
        return self.red(torch.cat([antes_y_mascara, despues], 1))


# ── Reusado de tu proyecto anterior (Estudio IA, model.py): U-Net pix2pix de 8 niveles con InstanceNorm,
# LeakyReLU, convoluciones transpuestas, dropout en el fondo y salida «solo la diferencia» que empieza casi
# como copia exacta. Cambios: entra la máscara como 4.º canal y la diferencia se da en escala 0–1.
def _iniciar_pesos(m):
    if isinstance(m, (nn.Conv2d, nn.ConvTranspose2d)):
        nn.init.normal_(m.weight, 0.0, 0.02)
    elif isinstance(m, nn.InstanceNorm2d) and m.weight is not None:
        nn.init.normal_(m.weight, 1.0, 0.02)
        nn.init.zeros_(m.bias)


def _baja(ci, co, norma=True):
    capas = [nn.Conv2d(ci, co, 4, 2, 1, bias=not norma)]
    if norma:
        capas.append(nn.InstanceNorm2d(co, affine=True))
    return nn.Sequential(*capas, nn.LeakyReLU(0.2, inplace=True))


class _Sube(nn.Module):
    def __init__(self, ci, co, dropout=0.0):
        super().__init__()
        capas = [nn.ConvTranspose2d(ci, co, 4, 2, 1, bias=False), nn.InstanceNorm2d(co, affine=True)]
        if dropout:
            capas.append(nn.Dropout(dropout))
        self.red = nn.Sequential(*capas, nn.ReLU(inplace=True))

    def forward(self, x, salto):
        return torch.cat([self.red(x), salto], 1)


class Pix2Pix(nn.Module):
    """Generador de tu proyecto anterior (ngf = base; tu proyecto usaba 64). Baja 8 veces: el lado de trabajo
    debe ser múltiplo de 256 (512, 768, 1024)."""
    MULTIPLO = 256

    def __init__(self, base=64):
        super().__init__()
        g = base
        self.base = g
        self.d1 = nn.Sequential(nn.Conv2d(4, g, 4, 2, 1), nn.LeakyReLU(0.2, inplace=True))
        self.d2, self.d3, self.d4 = _baja(g, g * 2), _baja(g * 2, g * 4), _baja(g * 4, g * 8)
        self.d5, self.d6, self.d7 = _baja(g * 8, g * 8), _baja(g * 8, g * 8), _baja(g * 8, g * 8)
        self.d8 = _baja(g * 8, g * 8, norma=False)
        self.u1 = _Sube(g * 8, g * 8, 0.5)
        self.u2 = _Sube(g * 16, g * 8, 0.5)
        self.u3 = _Sube(g * 16, g * 8, 0.5)
        self.u4 = _Sube(g * 16, g * 8)
        self.u5 = _Sube(g * 16, g * 4)
        self.u6 = _Sube(g * 8, g * 2)
        self.u7 = _Sube(g * 4, g)
        self.u8 = nn.ConvTranspose2d(g * 2, 3, 4, 2, 1)
        self.apply(_iniciar_pesos)
        with torch.no_grad():  # iniciar_residual_identidad: al empezar, casi una copia exacta de la foto
            self.u8.weight.mul_(0.01)
            self.u8.bias.zero_()

    def forward(self, x):
        e1 = self.d1(x); e2 = self.d2(e1); e3 = self.d3(e2); e4 = self.d4(e3)  # noqa: E702
        e5 = self.d5(e4); e6 = self.d6(e5); e7 = self.d7(e6); e8 = self.d8(e7)  # noqa: E702
        y = self.u1(e8, e7); y = self.u2(y, e6); y = self.u3(y, e5); y = self.u4(y, e4)  # noqa: E702
        y = self.u5(y, e3); y = self.u6(y, e2); y = self.u7(y, e1)  # noqa: E702
        return torch.tanh(self.u8(y))  # la diferencia, entre −1 y 1


class JuezPix2Pix(nn.Module):
    """El discriminador PatchGAN 70×70 de tu proyecto anterior (con InstanceNorm). Solo en la PC."""

    def __init__(self, base=64):
        super().__init__()
        c = base
        self.red = nn.Sequential(
            nn.Conv2d(7, c, 4, 2, 1), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c, c * 2, 4, 2, 1, bias=False), nn.InstanceNorm2d(c * 2), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c * 2, c * 4, 4, 2, 1, bias=False), nn.InstanceNorm2d(c * 4), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c * 4, c * 8, 4, 1, 1, bias=False), nn.InstanceNorm2d(c * 8), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c * 8, 1, 4, 1, 1))
        self.apply(_iniciar_pesos)

    def forward(self, antes_y_mascara, despues):
        return self.red(torch.cat([antes_y_mascara, despues], 1))


TIPOS = {"color": MiEdicion, "transformacion": Pix2Pix}
# modelos de transformación guardados antes del 6-dic-2026 (sin «arq»): la red propia de 5 niveles
ARQUITECTURAS = {"pix2pix": Pix2Pix, "unet5": Transformacion, "mi_edicion": MiEdicion}


def crear(tipo="color", base=None, arq=None):
    clase = ARQUITECTURAS[arq] if arq else TIPOS[tipo]
    return clase(base) if base else clase()


def arq_de(modelo):
    return {Pix2Pix: "pix2pix", Transformacion: "unet5", MiEdicion: "mi_edicion"}[type(modelo)]


def juez_para(modelo):
    return JuezPix2Pix() if isinstance(modelo, Pix2Pix) else Juez()


def multiplo(tipo):
    return getattr(TIPOS[tipo], "MULTIPLO", 8)


def aplicar_correccion(x, correccion, limite=None):
    """La foto (canales 0–2 de la entrada) más la corrección, dentro de 0–1.
    Con `limite` (1×1×L×L, 0–1) la corrección solo actúa dentro de la silueta."""
    if limite is not None:
        correccion = correccion * limite
    return (x[:, :3] + correccion).clamp(0, 1)


# ---------- silueta (de tu proyecto anterior: mascara_cuerpo; allá el fondo era blanco) ----------
# Va fuera de la red, en el código de la app (aquí y en el teléfono): solo comparar colores y agrandar una
# máscara. Sin modelos de terceros.
def fondo(antes):
    """Color del fondo (mediana de la orilla del cuadro) y si es liso (≥ 80 % de la orilla parecida)."""
    orilla = torch.cat([antes[:, :, :4].flatten(2), antes[:, :, -4:].flatten(2),
                        antes[:, :, :, :4].flatten(2), antes[:, :, :, -4:].flatten(2)], 2)
    ref = orilla.median(2).values[..., None, None]
    liso = ((orilla - ref[..., 0]).abs().amax(1) < 0.08).float().mean(1) >= 0.8
    return ref, liso


def silueta(img, ref, umbral=0.08, ancho=0.02):
    """1 = cuerpo, 0 = fondo, suave en el contorno."""
    return torch.sigmoid(((img - ref).abs().amax(1, keepdim=True) - umbral) / ancho)


MARGEN_SILUETA = 0.04  # cuánto puede salirse el cambio del contorno del «antes» (fracción del lado)


def limite_silueta(antes, persona=None, margen=MARGEN_SILUETA):
    """Dónde puede cambiar la foto: la silueta del «antes» agrandada un margen y con la orilla suave.
    `persona` (B×1×L×L) viene de MediaPipe; donde vale −1 no se sabe y se usa el fondo liso.
    Si no hay ni persona ni fondo liso, toda la foto."""
    ref, liso = fondo(antes)
    cuerpo = (silueta(antes, ref) > 0.5).float()
    if persona is not None:
        tiene = persona.flatten(1).amin(1) >= 0
        cuerpo = torch.where(tiene[:, None, None, None], (persona > 0.5).float(), cuerpo)
        liso = liso | tiene
    # agrandar y suavizar en dos pasadas (a lo ancho y a lo alto): mismo resultado que un cuadro de
    # (2r+1)², pero cientos de veces más rápido con márgenes grandes
    r = max(1, round(margen * antes.shape[-1]))
    cuerpo = F.max_pool2d(F.max_pool2d(cuerpo, (1, 2 * r + 1), 1, (0, r)), (2 * r + 1, 1), 1, (r, 0))
    s = max(1, r // 2)
    cuerpo = F.avg_pool2d(cuerpo, (1, 2 * s + 1), 1, (0, s), count_include_pad=False)
    cuerpo = F.avg_pool2d(cuerpo, (2 * s + 1, 1), 1, (s, 0), count_include_pad=False)
    return torch.where(liso[:, None, None, None], cuerpo, torch.ones_like(cuerpo))


def parametros(m):
    return sum(p.numel() for p in m.parameters())


def tipo_de(modelo):
    return "transformacion" if isinstance(modelo, (Transformacion, Pix2Pix)) else "color"


def guardar(ruta, modelo, extra=None):
    datos = {"tipo": tipo_de(modelo), "arq": arq_de(modelo), "base": modelo.base, "estado": modelo.state_dict()}
    if extra:
        datos.update(extra)
    tmp = str(ruta) + ".tmp"
    torch.save(datos, tmp)
    import os
    os.replace(tmp, ruta)


def cargar(ruta, dispositivo="cpu"):
    datos = torch.load(ruta, map_location=dispositivo, weights_only=True)
    tipo = datos.get("tipo", "color")
    arq = datos.get("arq") or ("unet5" if tipo == "transformacion" else "mi_edicion")
    m = crear(tipo, int(datos.get("base", 24)), arq)
    m.load_state_dict(datos["estado"])
    m.figura = bool(datos.get("figura", False))  # entrenado recortado a la figura (ver aplicar.py)
    m.limite_silueta = bool(datos.get("limite_silueta", False))  # el cambio solo dentro de la silueta
    m.margen_silueta = float(datos.get("margen_silueta", MARGEN_SILUETA))
    m.persona = bool(datos.get("persona", False))  # entrenado con la persona de MediaPipe
    return m.to(dispositivo).eval(), datos
