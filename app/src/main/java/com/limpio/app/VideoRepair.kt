package com.limpio.app

import android.media.MediaExtractor
import android.media.MediaMetadataRetriever
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Error
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import kotlin.math.abs

/** Utilidades de video sin índice. */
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
}

enum class RepairStep(val label: String) {
    CHECK("Revisar el video"), COPY("Crear la copia (el original no se toca)"), VERIFY("Verificar la copia"), SAVE("Guardar la copia")
}

/**
 * Reparar un video SIN tocar el original: 1) se revisa, 2) se crea una copia con índice,
 * 3) se verifica la copia (todos los cuadros, duración, datos y saltos), 4) solo entonces se guarda.
 * Si algo no cuadra, se borra la copia y se explica por qué.
 */
object RepairJob {
    var path by mutableStateOf<String?>(null)
        private set
    var step by mutableStateOf(RepairStep.CHECK)
        private set
    var progress by mutableFloatStateOf(0f)
        private set
    var running by mutableStateOf(false)
        private set
    var donePath by mutableStateOf<String?>(null)
        private set
    var message by mutableStateOf<String?>(null)
        private set
    var failed by mutableStateOf(false)
        private set
    /** Se llama al guardar una copia (para recargar la carpeta). */
    var onSaved: (() -> Unit)? = null

    @Volatile private var cancel = false
    private var job: Job? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    fun start(p: String) {
        if (running) return
        path = p; step = RepairStep.CHECK; progress = 0f; running = true
        donePath = null; message = null; failed = false; cancel = false
        job = scope.launch {
            val r = withContext(Dispatchers.IO) { runCatching { work(p) } }
            running = false
            r.onSuccess { (out, msg) -> donePath = out; message = msg; failed = false; if (out != null) onSaved?.invoke() }
            r.onFailure { e ->
                failed = true
                message = when (e) {
                    is InterruptedException -> "Cancelado. Se borró la copia; tu original no se tocó."
                    else -> (e.message ?: "No se pudo reparar") + "\n\nSe borró la copia; tu original no se tocó."
                }
            }
        }
    }

    fun cancel() { cancel = true }
    fun close() { if (!running) { path = null; donePath = null; message = null } }

    private fun set(s: RepairStep, p: Float) { scope.launch { step = s; progress = p } }

    /** Devuelve (copia guardada o null si no hacía falta, mensaje). */
    private fun work(p: String): Pair<String?, String> {
        val src = File(p)
        // 1) Revisar
        set(RepairStep.CHECK, 0f)
        val info = FragMp4.probe(src)
        if (!info.fragmented) return null to "Este video ya tiene su índice: no necesita reparación. No se hizo nada."
        if (info.samples == 0L) throw java.io.IOException("El video no tiene cuadros legibles")
        val dir = src.parentFile ?: throw java.io.IOException("Carpeta no válida")
        if (dir.usableSpace < src.length() + (64L shl 20))
            throw java.io.IOException("No hay espacio libre suficiente: se necesitan ${src.length() shr 20} MB")

        var out = File(dir, src.nameWithoutExtension + " (reparado).mp4")
        var n = 2
        while (out.exists()) out = File(dir, src.nameWithoutExtension + " (reparado $n).mp4").also { n++ }
        val tmp = File(dir, ".reparando_" + out.name)
        tmp.delete()
        try {
            // 2) Copia (el original solo se lee)
            set(RepairStep.COPY, 0f)
            val written = FragMp4.defragment(src, tmp, { f -> set(RepairStep.COPY, f) }, { cancel })

            // 3) Verificar
            set(RepairStep.VERIFY, 0f)
            val check = FragMp4.probe(tmp)
            if (check.fragmented) throw java.io.IOException("La copia sigue sin índice")
            if (check.samples != info.samples || written.samples != info.samples)
                throw java.io.IOException("Faltan cuadros en la copia: ${check.samples} de ${info.samples}")
            if (check.dataBytes != info.dataBytes)
                throw java.io.IOException("La copia no trae todos los datos")
            if (abs(check.durationMs - info.durationMs) > 1000)
                throw java.io.IOException("La duración no coincide: ${check.durationMs / 1000} s vs ${info.durationMs / 1000} s")
            set(RepairStep.VERIFY, 0.15f)
            // Que Android también la vea completa (aquí falló la primera vez).
            val androidDur = VideoRepair.durationMs(tmp.absolutePath)
            if (abs(androidDur - info.durationMs) > maxOf(1500L, info.durationMs / 100))
                throw java.io.IOException("Android lee otra duración: ${androidDur / 1000} s en vez de ${info.durationMs / 1000} s")
            val seen = countSamples(tmp) { f -> set(RepairStep.VERIFY, 0.15f + f * 0.75f) }
            if (seen != info.samples)
                throw java.io.IOException("Android solo ve $seen de ${info.samples} cuadros en la copia")
            checkSeeks(tmp, info.durationMs)
            if (cancel) throw InterruptedException()
            set(RepairStep.VERIFY, 1f)

            // 4) Guardar
            set(RepairStep.SAVE, 1f)
            if (!tmp.renameTo(out)) throw java.io.IOException("No se pudo guardar la copia")
            out.setLastModified(src.lastModified())
            return out.absolutePath to
                "Copia verificada: \"${out.name}\" · ${MediaUtil.fmtTime(info.durationMs)} · ${info.samples} cuadros completos · " +
                "se puede adelantar.\n\nTu original no se tocó. Revisa la copia y, si está bien, borra el original tú mismo."
        } catch (e: Throwable) {
            tmp.delete()
            throw e
        }
    }

    /** Recorre la copia con el lector de Android contando cuadros. */
    private fun countSamples(f: File, progress: (Float) -> Unit): Long {
        val ex = MediaExtractor()
        try {
            ex.setDataSource(f.absolutePath)
            for (i in 0 until ex.trackCount) {
                val m = ex.getTrackFormat(i).getString(android.media.MediaFormat.KEY_MIME) ?: continue
                if (m.startsWith("video/") || m.startsWith("audio/")) ex.selectTrack(i)
            }
            var n = 0L
            val total = f.length().coerceAtLeast(1)
            var bytes = 0L
            while (ex.sampleTrackIndex >= 0) {
                n++
                bytes += ex.sampleSize.coerceAtLeast(0)
                if (n % 2000 == 0L) { progress((bytes.toFloat() / total).coerceAtMost(1f)); if (cancel) throw InterruptedException() }
                if (!ex.advance()) break
            }
            return n
        } finally { ex.release() }
    }

    /** Saltar a varios puntos y comprobar que llega cerca. */
    private fun checkSeeks(f: File, durMs: Long) {
        if (durMs < 4000) return
        val ex = MediaExtractor()
        try {
            ex.setDataSource(f.absolutePath)
            val v = (0 until ex.trackCount).firstOrNull {
                ex.getTrackFormat(it).getString(android.media.MediaFormat.KEY_MIME)?.startsWith("video/") == true
            } ?: return
            ex.selectTrack(v)
            for (frac in listOf(0.25, 0.5, 0.9)) {
                val target = (durMs * 1000 * frac).toLong()
                ex.seekTo(target, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)
                val t = ex.sampleTime
                if (t < 0 || t > target + 1_000_000 || target - t > 20_000_000)
                    throw java.io.IOException("No se puede saltar al ${(frac * 100).toInt()} % del video en la copia")
            }
        } finally { ex.release() }
    }
}

/** Ventana con los pasos y la barra de progreso. */
@Composable
fun RepairDialog(onPlay: (String) -> Unit) {
    val p = RepairJob.path ?: return
    AlertDialog(
        onDismissRequest = { RepairJob.close() },
        title = { Text(if (RepairJob.running) "Reparando video" else if (RepairJob.failed) "No se pudo reparar" else "Reparar video") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(File(p).name, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (RepairJob.running || RepairJob.message == null) RepairStep.entries.forEach { s ->
                    val cur = RepairJob.step
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        when {
                            s.ordinal < cur.ordinal -> Icon(Icons.Filled.CheckCircle, null, tint = Color(0xFF1B7F4B), modifier = Modifier.size(20.dp))
                            s == cur -> CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                            else -> Icon(Icons.Filled.RadioButtonUnchecked, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
                        }
                        Spacer(Modifier.width(10.dp))
                        Text(s.label, fontWeight = if (s == cur) FontWeight.SemiBold else FontWeight.Normal)
                    }
                    if (s == cur && (s == RepairStep.COPY || s == RepairStep.VERIFY)) {
                        LinearProgressIndicator(progress = { RepairJob.progress }, modifier = Modifier.fillMaxWidth().height(6.dp))
                        Text("${(RepairJob.progress * 100).toInt()} %", style = MaterialTheme.typography.labelSmall)
                    }
                }
                RepairJob.message?.let { m ->
                    Row(verticalAlignment = Alignment.Top) {
                        Icon(
                            if (RepairJob.failed) Icons.Filled.Error else Icons.Filled.CheckCircle, null,
                            tint = if (RepairJob.failed) Color(0xFFC62828) else Color(0xFF1B7F4B)
                        )
                        Spacer(Modifier.width(10.dp))
                        Text(m)
                    }
                }
            }
        },
        confirmButton = {
            when {
                RepairJob.running -> TextButton(onClick = { RepairJob.cancel() }) { Text("Cancelar") }
                RepairJob.donePath != null -> TextButton(onClick = { val d = RepairJob.donePath!!; RepairJob.close(); onPlay(d) }) { Text("Ver la copia") }
                else -> TextButton(onClick = { RepairJob.close() }) { Text("Cerrar") }
            }
        },
        dismissButton = {
            if (!RepairJob.running && RepairJob.donePath != null) TextButton(onClick = { RepairJob.close() }) { Text("Cerrar") }
        }
    )
}
