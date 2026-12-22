package com.limpio.app

import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.media.MediaMuxer
import java.io.File
import java.nio.ByteBuffer

/**
 * Videos MP4 "por fragmentos" (grabaciones de pantalla, transmisiones descargadas…) no traen el
 * índice que dice dónde está cada segundo: se reproducen, pero no se sabe su duración ni se puede
 * adelantar. Aquí se reacomodan en un MP4 normal SIN volver a codificar (misma calidad).
 */
object VideoRepair {
    /** Duración leída por Android (aunque el reproductor no la conozca). 0 si no se sabe. */
    fun durationMs(path: String): Long {
        val r = MediaMetadataRetriever()
        return try {
            r.setDataSource(path)
            r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 0L
        } catch (e: Exception) { 0L } finally { try { r.release() } catch (_: Exception) {} }
    }

    fun canTry(path: String) = File(path).extension.lowercase() in setOf("mp4", "m4v", "mov", "3gp")

    /**
     * Copia [src] a [dst] como MP4 con índice. [progress] va de 0 a 1.
     * Devuelve null si salió bien, o el motivo si no.
     */
    fun remux(src: String, dst: File, progress: (Float) -> Unit = {}): String? {
        val ex = MediaExtractor()
        var muxer: MediaMuxer? = null
        try {
            ex.setDataSource(src)
            val total = durationMs(src) * 1000
            muxer = MediaMuxer(dst.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            val map = HashMap<Int, Int>()
            var maxSize = 1 shl 20
            for (i in 0 until ex.trackCount) {
                val f = ex.getTrackFormat(i)
                val mime = f.getString(MediaFormat.KEY_MIME) ?: continue
                if (!mime.startsWith("video/") && !mime.startsWith("audio/")) continue
                try {
                    map[i] = muxer.addTrack(f)
                    ex.selectTrack(i)
                    if (f.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) maxSize = maxOf(maxSize, f.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE))
                } catch (e: Exception) { /* pista que MP4 no acepta: se omite */ }
            }
            if (map.isEmpty()) return "El archivo no tiene pistas de video o audio que se puedan copiar"
            rotation(src)?.let { muxer.setOrientationHint(it) }
            muxer.start()
            val buf = ByteBuffer.allocate(maxOf(maxSize, 4 shl 20))
            val info = MediaCodec.BufferInfo()
            var lastReport = 0L
            while (true) {
                buf.clear()
                val n = ex.readSampleData(buf, 0)
                if (n < 0) break
                val out = map[ex.sampleTrackIndex]
                if (out != null) {
                    info.offset = 0
                    info.size = n
                    info.presentationTimeUs = ex.sampleTime.coerceAtLeast(0)
                    info.flags = if (ex.sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0
                    muxer.writeSampleData(out, buf, info)
                    if (total > 0 && info.presentationTimeUs - lastReport > 500_000) {
                        lastReport = info.presentationTimeUs
                        progress((info.presentationTimeUs.toFloat() / total).coerceIn(0f, 1f))
                    }
                }
                ex.advance()
            }
            muxer.stop()
            progress(1f)
            return null
        } catch (e: Exception) {
            return e.message ?: "No se pudo reacomodar"
        } finally {
            try { muxer?.release() } catch (_: Exception) {}
            ex.release()
        }
    }

    private fun rotation(path: String): Int? {
        val r = MediaMetadataRetriever()
        return try {
            r.setDataSource(path)
            r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION)?.toIntOrNull()?.takeIf { it in setOf(90, 180, 270) }
        } catch (e: Exception) { null } finally { try { r.release() } catch (_: Exception) {} }
    }

    /**
     * Repara SIN tocar el original: escribe "nombre (reparado).mp4" junto a él. Solo se conserva la copia
     * si pesa casi lo mismo que el original y dura lo mismo; si no, se borra la copia.
     * Devuelve la ruta de la copia, o lanza el motivo del fallo.
     */
    fun repairCopy(path: String, progress: (Float) -> Unit): Result<String> {
        val src = File(path)
        val dir = src.parentFile ?: return Result.failure(Exception("Carpeta no válida"))
        if (dir.usableSpace < src.length() + (50L shl 20))
            return Result.failure(Exception("No hay espacio libre suficiente (se necesitan ${src.length() shr 20} MB)"))
        var out = File(dir, src.nameWithoutExtension + " (reparado).mp4")
        var n = 2
        while (out.exists()) out = File(dir, src.nameWithoutExtension + " (reparado $n).mp4").also { n++ }
        val tmp = File(dir, ".reparando_" + out.name)
        tmp.delete()
        val err = remux(path, tmp, progress)
        if (err != null) { tmp.delete(); return Result.failure(Exception(err)) }
        val before = durationMs(path)
        val after = durationMs(tmp.absolutePath)
        // La copia debe traer prácticamente todos los datos: si pesa mucho menos, quedó incompleta.
        val ratio = tmp.length().toDouble() / src.length().coerceAtLeast(1)
        val badDur = after <= 0 || (before > 0 && kotlin.math.abs(after - before) > maxOf(2000L, before / 50))
        if (ratio < 0.95 || badDur) {
            tmp.delete()
            return Result.failure(Exception(
                "La copia quedó incompleta (${(ratio * 100).toInt()} % de los datos, ${after / 1000} s). El original no se tocó."
            ))
        }
        if (!tmp.renameTo(out)) { tmp.delete(); return Result.failure(Exception("No se pudo guardar la copia")) }
        out.setLastModified(src.lastModified())
        return Result.success(out.absolutePath)
    }
}
