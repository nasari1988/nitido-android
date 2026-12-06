# Nítido Entrenador

App de escritorio (PySide6) que aprende **tu edición** con pares antes/después, la convierte para la
NPU del Poco F7 y la manda al teléfono por Wi-Fi. Tus fotos nunca salen de la PC.

## Instalar (una vez)

```
cd entrenador
bash instalar.sh          # con la NVIDIA si el driver responde
bash instalar.sh --cpu    # solo procesador
```

Crea `.venv` aquí, instala PyTorch 2.7.1 con la CUDA que acepte tu driver y lo demás de
`requisitos.txt` (versiones fijas), revisa que PyTorch vea la GTX 1650 y crea «Nítido Entrenador» en el
menú de aplicaciones. Todo queda también en `registros/instalar-*.log`. Si cambia `requisitos.txt`,
vuelve a correrlo.

## Abrir

Desde el menú de aplicaciones, o `python3 nitido_entrenador.py`.

## Autoprueba

`Herramientas › Autoprueba` (o `python3 nitido_entrenador.py --autoprueba`): con fotos inventadas
prueba la preparación, el entrenamiento (con memoria llena simulada, pausa y reanudar), la aplicación a
una foto nueva, la conversión, el envío por Wi-Fi y cuánto aguanta tu tarjeta. Deja el reporte en
`registros/autoprueba-*.txt`; «Copiar resultado» lo copia para pegarlo en el chat.

## Cómo funciona

1. **Cargar pares**: empareja por nombre, alinea solo (movimiento, giro leve, tamaño, recorte de la
   edición), rellena a cuadrado repitiendo la orilla y reduce sin deformar. Lo que no se puede alinear
   se aparta; nada se borra.
2. **Aumentos**: espejo y giros de 90° (8 variantes por par; cada vuelta usa una al azar). Nunca recortes ni cambios de color. Tamaño de trabajo inicial: 768×768.
3. **Tipo de modelo** (Entrenamiento › Ajustes avanzados): «Transformación» (pix2pix propio con juez,
   para cambiar contenido como la ropa; 512×512, solo espejo) o «Tono y color» (U-Net chica que solo
   corrige color y tono). Cambiar de tipo empieza de cero y guarda el modelo anterior en `modelo-anterior-…`.
   **Entrenar**: U-Net chica (solo operaciones que la NPU hace bien) en un proceso aparte; el lote baja
   solo si se llena la memoria; pausar guarda y se puede reanudar después; se guarda la mejor vuelta.
   «Parecido» = cuánto de tu edición reproduce en pares que no vio (0 % nada, 100 % igual a ti).
4. **Probar**: aplica la mejor vuelta a una carpeta; la corrección se calcula reducida y se suma a la foto
   original a resolución completa.
5. **Mandar**: ONNX opset 17 de entrada fija → simulación W8A16 y comparación (si se aleja, no se manda
   nada) → QAIRT 2.42.0.251225 (v73, SoC 43; se descarga solo) → `mi_edicion.bin`,
   `mi_edicion_ctx.onnx`, `mi_edicion_ctx.onnx.json` (con clave `info`) → Wi-Fi con QR y clave de un
   solo uso.

## Qué no sube a GitHub

`.venv/`, `.venv-sdk/`, `proyectos/` (tus datos y modelos), `sdk/` (Qualcomm) y `registros/`.
