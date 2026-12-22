package com.limpio.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Environment
import android.os.IBinder
import android.os.PowerManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** Un original guardado en el respaldo tras convertirlo. */
data class BackupEntry(
    val backup: String,     // dónde está guardado ahora el original
    val original: String,   // dónde estaba (y a dónde vuelve si se restaura)
    val converted: String,  // la versión convertida
    val savedAt: Long,
    val originalSize: Long,
    val convertedSize: Long
) {
    fun expiresAt() = savedAt + ConvertBackup.KEEP_MS
}

/**
 * Respaldo de conversiones: el original de un video convertido se guarda aquí 7 días por si algo
 * no quedó bien, y luego se borra solo. Carpeta oculta con .nomedia (no aparece en la galería).
 */
object ConvertBackup {
    const val KEEP_MS = 7L * 24 * 60 * 60 * 1000
    var entries by mutableStateOf<List<BackupEntry>>(emptyList())
        private set

    fun dir(): File = File(Environment.getExternalStorageDirectory(), ".Respaldo de conversiones").apply {
        mkdirs()
        File(this, ".nomedia").let { if (!it.exists()) runCatching { it.createNewFile() } }
    }

    private fun index(ctx: Context) = File(ctx.filesDir, "respaldo_conversiones.json")

    fun load(ctx: Context) {
        entries = try {
            val a = JSONArray(index(ctx).takeIf { it.exists() }?.readText() ?: "[]")
            (0 until a.length()).map { i ->
                val o = a.getJSONObject(i)
                BackupEntry(o.getString("b"), o.getString("o"), o.getString("c"), o.getLong("t"), o.optLong("so"), o.optLong("sc"))
            }.filter { File(it.backup).exists() }
        } catch (e: Exception) { emptyList() }
    }

    private fun save(ctx: Context) {
        val a = JSONArray()
        entries.forEach { e ->
            a.put(JSONObject().put("b", e.backup).put("o", e.original).put("c", e.converted).put("t", e.savedAt)
                .put("so", e.originalSize).put("sc", e.convertedSize))
        }
        val tmp = File(index(ctx).absolutePath + ".tmp")
        tmp.writeText(a.toString())
        tmp.renameTo(index(ctx))
    }

    /** Mueve el original al respaldo. Devuelve la ruta del respaldo, o null si no se pudo. */
    fun moveIn(original: File): File? {
        val d = dir()
        var t = File(d, original.name)
        var n = 2
        while (t.exists()) t = File(d, "${original.nameWithoutExtension} ($n).${original.extension}").also { n++ }
        return if (FileMove.move(original, t)) t else null
    }

    fun record(ctx: Context, e: BackupEntry) {
        entries = entries + e
        save(ctx)
    }

    /** Regresa el original a su lugar; la versión convertida queda como "(convertido)". */
    fun restore(ctx: Context, e: BackupEntry): String? {
        val orig = File(e.original)
        val conv = File(e.converted)
        val b = File(e.backup)
        if (!b.exists()) return "El respaldo ya no existe"
        if (orig.exists() && orig.absolutePath != conv.absolutePath) return "Ya hay otro archivo con ese nombre"
        if (conv.exists() && conv.absolutePath == orig.absolutePath) {
            val existing = conv.parentFile?.list()?.toSet().orEmpty()
            val newConv = File(conv.parentFile, ConvertMath.outputName(conv.name, existing))
            if (!FileMove.move(conv, newConv)) return "No se pudo apartar la versión convertida"
        }
        if (!FileMove.move(b, orig)) return "No se pudo regresar el original"
        entries = entries - e
        save(ctx)
        FileOps.rescan(ctx, listOf(orig.absolutePath))
        return null
    }

    /** Borra para siempre: los vencidos (o todos si [all]). Devuelve bytes liberados. */
    fun purge(ctx: Context, all: Boolean = false): Long {
        val now = System.currentTimeMillis()
        val gone = entries.filter { all || it.expiresAt() <= now }
        var freed = 0L
        gone.forEach { e -> File(e.backup).let { freed += it.length(); it.delete() } }
        entries = entries - gone.toSet()
        save(ctx)
        return freed
    }

    fun delete(ctx: Context, e: BackupEntry) {
        File(e.backup).delete()
        entries = entries - e
        save(ctx)
    }
}

/** Mover archivos con respaldo de copia (cuando renombrar no se puede). */
object FileMove {
    fun move(from: File, to: File): Boolean {
        if (from.renameTo(to)) return true
        return try {
            from.copyTo(to, overwrite = false)
            if (to.length() == from.length()) { from.delete(); true } else { to.delete(); false }
        } catch (e: Exception) { to.delete(); false }
    }
}

/** El trabajo de convertir un video (lo usan la conversión individual y el lote). */
object ConvertCore {
    fun countExtra(path: String): String? {
        val ex = android.media.MediaExtractor()
        return try {
            ex.setDataSource(path)
            var audio = 0; var subs = 0
            for (i in 0 until ex.trackCount) {
                val m = ex.getTrackFormat(i).getString(android.media.MediaFormat.KEY_MIME).orEmpty()
                if (m.startsWith("audio/")) audio++
                else if (m.startsWith("text/") || m.contains("subrip") || m.contains("tx3g") || m.contains("vtt") || m.startsWith("application/x-subrip")) subs++
            }
            listOfNotNull(
                if (audio > 1) "$audio audios" else null,
                if (subs > 0) "$subs ${if (subs == 1) "subtítulo" else "subtítulos"}" else null
            ).joinToString(" y ").ifEmpty { null }
        } catch (e: Exception) { null } finally { ex.release() }
    }


    /** Convierte, verifica y guarda. Lanza el motivo si algo falla (la copia se borra; el original queda intacto). */
    suspend fun process(
        ctx: Context, src: String, p: VideoProbe, mode: ConvertMode, replace: Boolean, extraTracks: String?,
        onStep: (ConvertStep) -> Unit, onProgress: (Float) -> Unit
    ): Pair<String, BackupEntry?> {
        val srcFile = File(src)
        val dir = srcFile.parentFile ?: throw java.io.IOException("Carpeta no válida")
        val tmp = File(dir, ".convirtiendo_" + srcFile.nameWithoutExtension + ".mp4")
        try {
            if (dir.usableSpace < ConvertMath.estimateBytes(p, mode) + (100L shl 20))
                throw java.io.IOException("No hay espacio libre suficiente")
            tmp.delete()
            onStep(ConvertStep.CONVERT); onProgress(0f)
            VideoConvert.convert(ctx, src, tmp, mode) { f -> onProgress(f) }
            onStep(ConvertStep.VERIFY); onProgress(0f)
            val main = kotlinx.coroutines.CoroutineScope(Dispatchers.Main)
            val err = withContext(Dispatchers.IO) { VideoConvert.verify(ctx, p, tmp) { f -> main.launch { onProgress(f) } } }
            if (err != null) throw java.io.IOException(err)
            onStep(ConvertStep.SAVE); onProgress(1f)
            val r = withContext(Dispatchers.IO) { save(ctx, srcFile, tmp, replace, extraTracks) }
            FileOps.rescan(ctx, listOfNotNull(r.first, src))
            return r
        } catch (e: Throwable) {
            tmp.delete()
            throw e
        }
    }

    /** Guarda la copia verificada: reemplazando (con respaldo) o al lado del original. */
    fun save(ctx: Context, src: File, tmp: File, replace: Boolean, extraTracks: String?): Pair<String, BackupEntry?> {
        val dir = src.parentFile!!
        val modified = src.lastModified()
        if (replace && extraTracks == null) {
            val final = File(dir, src.nameWithoutExtension + ".mp4")
            // Otro archivo distinto ya tiene ese nombre: no se reemplaza nada.
            if (final.absolutePath == src.absolutePath || !final.exists()) {
                val backup = ConvertBackup.moveIn(src) ?: throw java.io.IOException("No se pudo guardar el original en el respaldo; no se reemplazó nada")
                if (!FileMove.move(tmp, final)) {
                    FileMove.move(backup, src) // regresar el original
                    throw java.io.IOException("No se pudo poner la copia en su lugar; el original se regresó")
                }
                final.setLastModified(modified)
                val e = BackupEntry(backup.absolutePath, src.absolutePath, final.absolutePath, System.currentTimeMillis(), backup.length(), final.length())
                ConvertBackup.record(ctx, e)
                return final.absolutePath to e
            }
        }
        val existing = dir.list()?.toSet().orEmpty()
        val out = File(dir, ConvertMath.outputName(src.name, existing))
        if (!FileMove.move(tmp, out)) throw java.io.IOException("No se pudo guardar la copia")
        out.setLastModified(modified)
        return out.absolutePath to null
    }

}

enum class ConvertStep(val label: String) {
    READ("Leer el video"), CONVERT("Convertir"), VERIFY("Verificar la copia"), SAVE("Guardar")
}

/** Conversión en curso (una a la vez). La UI y la notificación lo observan. */
object ConvertJob {
    var target by mutableStateOf<String?>(null)
        private set
    var probe by mutableStateOf<VideoProbe?>(null)
    var mode by mutableStateOf(ConvertMode.HEVC)
    var replace by mutableStateOf(true)
    var step by mutableStateOf(ConvertStep.READ)
        private set
    var progress by mutableFloatStateOf(0f)
        private set
    var running by mutableStateOf(false)
        private set
    var startedAt = 0L
        private set
    var result by mutableStateOf<String?>(null)
        private set
    var failed by mutableStateOf(false)
        private set
    var finalPath by mutableStateOf<String?>(null)
        private set
    var backupEntry by mutableStateOf<BackupEntry?>(null)
        private set
    var onSaved: (() -> Unit)? = null
    /** Pistas que la conversión no conserva (otros audios, subtítulos). Si hay, nunca se reemplaza. */
    var extraTracks by mutableStateOf<String?>(null)
        private set

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var job: Job? = null

    /** Abre la pantalla de opciones para un video. */
    fun open(ctx: Context, path: String) {
        if (running || BatchJob.running) return
        target = path; probe = null; result = null; failed = false; finalPath = null; backupEntry = null; extraTracks = null
        step = ConvertStep.READ; progress = 0f
        replace = ctx.getSharedPreferences("convertir", Context.MODE_PRIVATE).getBoolean("reemplazar", true)
        scope.launch {
            extraTracks = withContext(Dispatchers.IO) { ConvertCore.countExtra(path) }
            val p = withContext(Dispatchers.IO) { runCatching { VideoConvert.probe(ctx, path) } }
            p.onSuccess { probe = it; mode = if (ConvertMath.alreadyEfficient(it)) ConvertMode.FIX else ConvertMode.HEVC }
            p.onFailure { failed = true; result = "No se pudo leer el video: ${it.message}" }
        }
    }

    fun close() { if (!running) { target = null; probe = null; result = null } }

    fun setReplace(ctx: Context, v: Boolean) {
        replace = v
        ctx.getSharedPreferences("convertir", Context.MODE_PRIVATE).edit().putBoolean("reemplazar", v).apply()
    }

    fun cancel() { job?.cancel() }

    fun start(ctx: Context) {
        val src = target ?: return
        val p = probe ?: return
        if (running) return
        val app = ctx.applicationContext
        running = true; failed = false; result = null; startedAt = System.currentTimeMillis()
        step = ConvertStep.READ; progress = 0f
        runCatching { androidx.core.content.ContextCompat.startForegroundService(app, Intent(app, ConvertService::class.java)) }
        job = scope.launch {
            try {
                val (out, entry) = ConvertCore.process(app, src, p, mode, replace, extraTracks, { s -> step = s }, { f -> progress = f })
                finalPath = out; backupEntry = entry
                FileOps.rescan(app, listOfNotNull(out, src))
                val newSize = File(out).length()
                result = buildString {
                    append("\"${File(out).name}\" · ${MediaUtil.fmtTime(p.durationMs)} · ")
                    append("${formatSizeRaw(newSize)} (antes ${formatSizeRaw(p.sizeBytes)})")
                    if (newSize < p.sizeBytes) append(" · ahorraste ${formatSizeRaw(p.sizeBytes - newSize)}")
                    append("\n\n")
                    append(
                        if (entry != null) "Verificado y reemplazado. El original está en Respaldo de conversiones 7 días; luego se borra solo."
                        else "Copia verificada. Tu original no se tocó."
                    )
                }
                onSaved?.invoke()
            } catch (e: kotlinx.coroutines.CancellationException) {
                failed = true
                result = "Cancelado. Se borró la copia; tu original no se tocó."
            } catch (e: Throwable) {
                failed = true
                result = (e.message ?: "No se pudo convertir") + "\n\nSe borró la copia; tu original no se tocó."
            } finally {
                running = false
                runCatching { app.stopService(Intent(app, ConvertService::class.java)) }
                ConvertService.notifyDone(app, failed, result)
            }
        }
    }

    fun restoreLast(ctx: Context): String? {
        val e = backupEntry ?: return "No hay respaldo"
        val err = ConvertBackup.restore(ctx, e)
        if (err == null) { backupEntry = null; result = "Se restauró el original. La versión convertida quedó al lado como \"(convertido)\"." }
        return err
    }
}

private fun formatSizeRaw(b: Long): String = when {
    b >= 1L shl 30 -> String.format(java.util.Locale.US, "%.2f GB", b / (1024.0 * 1024 * 1024))
    b >= 1L shl 20 -> String.format(java.util.Locale.US, "%.0f MB", b / (1024.0 * 1024))
    else -> String.format(java.util.Locale.US, "%.0f KB", b / 1024.0)
}

/** Mantiene viva la conversión aunque salgas de la app, con avance en la notificación. */
class ConvertService : Service() {
    companion object {
        private const val CHANNEL = "conversion"
        private const val NOTIF_ID = 77
        private const val DONE_ID = 78

        fun notifyDone(ctx: Context, failed: Boolean, text: String?) {
            val nm = ctx.getSystemService(NOTIFICATION_SERVICE) as NotificationManager
            channel(nm)
            val open = PendingIntent.getActivity(
                ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
            )
            val n = NotificationCompat.Builder(ctx, CHANNEL)
                .setSmallIcon(if (failed) android.R.drawable.stat_notify_error else android.R.drawable.stat_sys_download_done)
                .setContentTitle(if (failed) "No se pudo convertir" else "Video convertido")
                .setContentText(text?.lineSequence()?.firstOrNull().orEmpty())
                .setStyle(NotificationCompat.BigTextStyle().bigText(text.orEmpty()))
                .setContentIntent(open).setAutoCancel(true).build()
            runCatching { nm.notify(DONE_ID, n) }
        }

        private fun channel(nm: NotificationManager) {
            if (Build.VERSION.SDK_INT >= 26) nm.createNotificationChannel(NotificationChannel(CHANNEL, "Convertir video", NotificationManager.IMPORTANCE_LOW))
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var wake: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        show()
        if (wake == null) wake = (getSystemService(POWER_SERVICE) as PowerManager)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "archivos:convert").apply { acquire(6 * 60 * 60_000L) }
        scope.launch {
            while (isActive && (ConvertJob.running || BatchJob.running)) { show(); delay(1500) }
            stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun show() {
        val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        channel(nm)
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val batch = BatchJob.running
        val sel = if (batch) BatchJob.selected() else emptyList()
        val cur = sel.firstOrNull { it.state == BatchState.RUNNING }
        val fin = sel.count { it.state == BatchState.DONE || it.state == BatchState.FAILED }
        val pct = if (batch) (((fin + (cur?.progress ?: 0f)) / sel.size.coerceAtLeast(1)) * 100).toInt() else (ConvertJob.progress * 100).toInt()
        val n: Notification = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(if (batch) "Procesando videos · $fin de ${sel.size}" else "Convirtiendo video · ${ConvertJob.step.label}")
            .setContentText(if (batch) cur?.let { File(it.path).name + " · " + it.step.label }.orEmpty() else ConvertJob.target?.let { File(it).name }.orEmpty())
            .setProgress(100, pct, false)
            .setOngoing(true).setOnlyAlertOnce(true)
            .setContentIntent(open)
            .build()
        ServiceCompat.startForeground(
            this, NOTIF_ID, n,
            if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0
        )
    }

    override fun onDestroy() {
        wake?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }
}
