"""Revisa que PyTorch vea la tarjeta y deja marcado que el entorno quedó listo.
La corre instalar.sh:  .venv/bin/python -m nitido.revisar <índice de PyTorch>"""
import json
import sys

from . import instalar, rutas, sistema


def main(argv):
    indice = argv[1] if len(argv) > 1 else "?"
    info = sistema.resumen()
    gpu = instalar.probar_gpu()
    cfg = rutas.leer_config()
    if gpu.get("disponible") and gpu.get("prueba"):
        print(f"✓ Sí: {gpu['nombre']} · {gpu['capacidad']} · {gpu['vram_gb']} GB · CUDA {gpu['cuda']}")
        cfg["usar_cpu"] = False
    else:
        print("! PyTorch no ve la tarjeta: " + (gpu.get("error") or "torch.cuda no la encuentra"))
        for consejo in sistema.consejos_gpu(info["nvidia"], info["modo_graficos"], torch_ve=False):
            print("  · " + consejo)
        print("  El Entrenador usará el procesador. Cuando arregles la tarjeta, vuelve a correr: bash instalar.sh")
        cfg["usar_cpu"] = True
    rutas.guardar_config(cfg)
    instalar.escribir_marca({"indice": indice, "torch": gpu.get("torch"), "gpu": gpu,
                             "python": info["python"]["version"], "sistema": info["sistema"]["nombre"]})
    print("Detalles: " + json.dumps(gpu, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
