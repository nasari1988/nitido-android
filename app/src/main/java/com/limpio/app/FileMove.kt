package com.limpio.app

import java.io.File

/** Mover, copiar y nombrar sin reemplazar nunca un archivo. No usa nada de Android: se prueba en cada compilación. */
object FileMove {
    /** "foto.jpg" → "foto (1).jpg" si ya existe. */
    fun uniqueTarget(dir: File, name: String): File {
        val first = File(dir, name)
        if (!first.exists()) return first
        val dot = name.lastIndexOf('.')
        val base = if (dot > 0) name.substring(0, dot) else name
        val ext = if (dot > 0) name.substring(dot) else ""
        var i = 1
        while (true) {
            val f = File(dir, "$base ($i)$ext")
            if (!f.exists()) return f
            i++
        }
    }

    /** "video.MP4" y "video.mp4" son el mismo archivo en el almacenamiento de Android. */
    fun same(a: File, b: File) = a.absolutePath.equals(b.absolutePath, ignoreCase = true)

    /** Copia completa o nada: si falla a medias, borra lo copiado. */
    fun copy(from: File, to: File): Boolean {
        if (to.exists()) return false
        val ok = try {
            from.copyRecursively(to, overwrite = false) && bytes(from) == bytes(to)
        } catch (e: Exception) { false }
        if (ok) to.setLastModified(from.lastModified()) else to.deleteRecursively()
        return ok
    }

    /** Instantáneo en el mismo almacenamiento; si no se puede, copia, comprueba y borra el origen. */
    fun move(from: File, to: File): Boolean {
        if (to.exists()) return false
        if (from.renameTo(to)) return true
        if (!copy(from, to)) return false
        from.deleteRecursively()
        return true
    }

    private fun bytes(f: File) = f.walkTopDown().filter { it.isFile }.sumOf { it.length() }
}
