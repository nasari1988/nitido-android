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


TIPOS = {"color": MiEdicion, "transformacion": Transformacion}


def crear(tipo="color", base=None):
    clase = TIPOS[tipo]
    return clase(base) if base else clase()


def aplicar_correccion(x, correccion):
    """La foto (canales 0–2 de la entrada) más la corrección, dentro de 0–1."""
    return (x[:, :3] + correccion).clamp(0, 1)


def parametros(m):
    return sum(p.numel() for p in m.parameters())


def tipo_de(modelo):
    return "transformacion" if isinstance(modelo, Transformacion) else "color"


def guardar(ruta, modelo, extra=None):
    datos = {"tipo": tipo_de(modelo), "base": modelo.base, "estado": modelo.state_dict()}
    if extra:
        datos.update(extra)
    tmp = str(ruta) + ".tmp"
    torch.save(datos, tmp)
    import os
    os.replace(tmp, ruta)


def cargar(ruta, dispositivo="cpu"):
    datos = torch.load(ruta, map_location=dispositivo, weights_only=True)
    m = crear(datos.get("tipo", "color"), int(datos.get("base", 24)))
    m.load_state_dict(datos["estado"])
    return m.to(dispositivo).eval(), datos
