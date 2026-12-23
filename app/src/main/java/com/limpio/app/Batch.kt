package com.limpio.app

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** Qué se le hace a cada video (una sola acción que lo deja todo resuelto). */
enum class BatchAction(val label: String) {
    CONVERT("Convertir a HEVC + AAC"), FIX("Solo arreglar"), NONE("Ya están bien")
}

enum class BatchState { WAIT, RUNNING, DONE, FAILED, SKIPPED }

class BatchItem(
    val path: String,
    val probe: VideoProbe?,
    val action: BatchAction,
    val problems: List<String>,
    val extra: String?,
    val estimate: Long
) {
    var selected by mutableStateOf(action != BatchAction.NONE)
    var state by mutableStateOf(BatchState.WAIT)
    var progress by mutableFloatStateOf(0f)
    var step by mutableStateOf(ConvertStep.READ)
    var message by mutableStateOf("")
    var newSize by mutableStateOf(0L)
}

/** Reglas puras de clasificación (se prueban en cada compilación). */
object BatchRules {
    val MODERN = setOf("video/hevc", "video/av01", "video/x-vnd.on2.vp9", "video/dolby-vision")

    fun problems(p: VideoProbe): List<String> = listOfNotNull(
        if (p.fragmented) "sin índice" else null,
        if (p.audioMime != null && !p.audioSupportedByPhone) "audio ${MediaUtil.audioNameShort(p.audioMime)} no compatible" else null
    )

    /**
     * H.264 u otro formato viejo → convertir (también arregla índice y audio en el mismo paso),
     * salvo que ya pese tan poco que no valga la pena y no tenga problemas.
     * HEVC/AV1/VP9 → solo arreglar si tiene problemas; si no, nada (reconvertir lo empeoraría).
     */
    fun action(p: VideoProbe, probs: List<String>, estimateHevc: Long): BatchAction {
        if (p.videoMime == null) return if (probs.isNotEmpty()) BatchAction.FIX else BatchAction.NONE
        val modern = p.videoMime in MODERN || ConvertMath.alreadyEfficient(p)
        return when {
            modern -> if (probs.isNotEmpty()) BatchAction.FIX else BatchAction.NONE
            probs.isNotEmpty() -> BatchAction.CONVERT
            p.sizeBytes > 0 && estimateHevc < p.sizeBytes * 0.85 -> BatchAction.CONVERT
            else -> BatchAction.NONE
        }
    }
}

/** Procesar una carpeta o categoría completa, video por video, en segundo plano. */
object BatchJob {
    enum class Phase { ANALYZE, PLAN, RUN, DONE }

    var visible by mutableStateOf(false)
        private set
    var title by mutableStateOf("")
        private set
    var phase by mutableStateOf(Phase.ANALYZE)
        private set
    var items by mutableStateOf<List<BatchItem>>(emptyList())
        private set
    var analyzed by mutableIntStateOf(0)
        private set
    var total by mutableIntStateOf(0)
        private set
    var running by mutableStateOf(false)
        private set
    var pauseRequested by mutableStateOf(false)
    var pausedReason by mutableStateOf<String?>(null)
        private set
    var replace by mutableStateOf(true)
    var startedAt = 0L
        private set
    var onChanged: (() -> Unit)? = null

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var job: Job? = null

    fun open(ctx: Context, label: String, videos: List<String>) {
        if (running || ConvertJob.running || TidyJob.running) return
        val app = ctx.applicationContext
        visible = true; title = label; phase = Phase.ANALYZE; items = emptyList()
        analyzed = 0; total = videos.size; pausedReason = null; pauseRequested = false
        replace = app.getSharedPreferences("convertir", Context.MODE_PRIVATE).getBoolean("reemplazar", true)
        job?.cancel()
        job = scope.launch {
            val out = ArrayList<BatchItem>()
            for (v in videos) {
                val it = withContext(Dispatchers.IO) {
                    val p = runCatching { VideoConvert.probe(app, v) }.getOrNull()
                    if (p == null) BatchItem(v, null, BatchAction.NONE, listOf("no se pudo leer"), null, 0)
                    else {
                        val probs = BatchRules.problems(p)
                        val estH = ConvertMath.estimateBytes(p, ConvertMode.HEVC)
                        val act = BatchRules.action(p, probs, estH)
                        val est = when (act) {
                            BatchAction.CONVERT -> estH
                            BatchAction.FIX -> ConvertMath.estimateBytes(p, ConvertMode.FIX)
                            BatchAction.NONE -> p.sizeBytes
                        }
                        BatchItem(v, p, act, probs, ConvertCore.countExtra(v), est)
                    }
                }
                out += it
                analyzed++
            }
            items = out
            phase = Phase.PLAN
        }
    }

    fun close() {
        if (running) return
        job?.cancel(); visible = false; items = emptyList()
    }

    fun setReplace(ctx: Context, v: Boolean) {
        replace = v
        ctx.getSharedPreferences("convertir", Context.MODE_PRIVATE).edit().putBoolean("reemplazar", v).apply()
    }

    fun selected() = items.filter { it.selected && it.action != BatchAction.NONE }

    /** Por qué pausar ahora (batería o espacio), o null. */
    private fun pauseCheck(ctx: Context, next: BatchItem): String? {
        val bat = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = bat?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = bat?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val plugged = (bat?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0
        if (!plugged && level >= 0 && level * 100 / scale.coerceAtLeast(1) < 20) return "Batería baja (menos de 20 %). Conecta el cargador y toca Continuar."
        val dir = File(next.path).parentFile
        if (dir != null && dir.usableSpace < next.estimate + (300L shl 20)) return "Falta espacio libre para el siguiente video. Libera espacio o vacía el respaldo, y toca Continuar."
        return null
    }

    fun start(ctx: Context, retryFailed: Boolean = false) {
        if (running) return
        val app = ctx.applicationContext
        if (retryFailed) items.filter { it.state == BatchState.FAILED }.forEach { it.state = BatchState.WAIT; it.message = "" }
        running = true; pauseRequested = false; pausedReason = null; phase = Phase.RUN
        if (startedAt == 0L || retryFailed) startedAt = System.currentTimeMillis()
        runCatching { androidx.core.content.ContextCompat.startForegroundService(app, Intent(app, ConvertService::class.java)) }
        job = scope.launch {
            try {
                for (item in selected()) {
                    if (item.state == BatchState.DONE || item.state == BatchState.SKIPPED) continue
                    if (pauseRequested) break
                    pauseCheck(app, item)?.let { pausedReason = it; return@launch }
                    val p = item.probe ?: run { item.state = BatchState.FAILED; item.message = "No se pudo leer"; null } ?: continue
                    item.state = BatchState.RUNNING
                    try {
                        val mode = if (item.action == BatchAction.CONVERT) ConvertMode.HEVC else ConvertMode.FIX
                        val (out, entry, lossless) = ConvertCore.process(app, item.path, p, mode, replace, item.extra,
                            { s -> item.step = s }, { f -> item.progress = f })
                        item.newSize = File(out).length()
                        item.state = BatchState.DONE
                        item.message = (if (lossless) "Arreglado sin recomprimir (el codificador no pudo con él)" else if (mode == ConvertMode.FIX) "Arreglado, misma calidad" else
                            "${formatSizeShort(p.sizeBytes)} → ${formatSizeShort(item.newSize)}") +
                            (if (entry == null && replace) " · copia aparte" + (item.extra?.let { " ($it)" } ?: "") else "")
                    } catch (e: kotlinx.coroutines.CancellationException) {
                        item.state = BatchState.WAIT; item.message = "Detenido (copia borrada)"
                        throw e
                    } catch (e: LeftAsIsException) {
                        item.state = BatchState.SKIPPED; item.message = e.message.orEmpty()
                    } catch (e: Throwable) {
                        item.state = BatchState.FAILED
                        item.message = (e.message ?: "Falló").trimEnd('.') + ". Original intacto"
                    }
                    onChanged?.invoke()
                }
                if (!pauseRequested) phase = Phase.DONE
            } finally {
                running = false
                runCatching { app.stopService(Intent(app, ConvertService::class.java)) }
                onChanged?.invoke()
                if (phase == Phase.DONE) ConvertService.notifyDone(app, false, summaryText())
            }
        }
    }

    fun stop() { pauseRequested = true; job?.cancel() }

    /** Android corta los trabajos en segundo plano a las 6 horas: se pausa y queda listo para continuar. */
    fun timeLimit() {
        pausedReason = "Android detuvo el trabajo tras 6 horas en segundo plano. Toca Continuar para seguir."
        job?.cancel()
    }

    fun done() = items.count { it.state == BatchState.DONE }
    /** Copias que quedaron junto al original en lugar de reemplazarlo. */
    fun beside() = items.count { it.state == BatchState.DONE && it.message.contains("copia aparte") }
    fun failed() = items.count { it.state == BatchState.FAILED }
    fun saved() = items.filter { it.state == BatchState.DONE && it.probe != null }.sumOf { (it.probe!!.sizeBytes - it.newSize).coerceAtLeast(0) }

    fun summaryText() = "${done()} listos · ${failed()} fallaron · ahorrado ${formatSizeShort(saved())}"
}

fun formatSizeShort(b: Long): String = when {
    b >= 1L shl 30 -> String.format(java.util.Locale.US, "%.1f GB", b / (1024.0 * 1024 * 1024))
    b >= 1L shl 20 -> String.format(java.util.Locale.US, "%.0f MB", b / (1024.0 * 1024))
    else -> String.format(java.util.Locale.US, "%.0f KB", b / 1024.0)
}

private val BGreen = Color(0xFF1B7F4B)
private val BOrange = Color(0xFFB35A00)
private val BRed = Color(0xFFC62828)
private val BBlue = Color(0xFF2E7D9A)

/** Pantalla del lote (análisis, plan, cola y resultado). */
@Composable
fun BatchScreen(onBackups: () -> Unit) {
    if (!BatchJob.visible) return
    BackHandler { if (!BatchJob.running) BatchJob.close() }
    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Box(Modifier.fillMaxSize()) {
            GlassBackground()
            Column(Modifier.fillMaxSize().statusBarsPadding()) {
                Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = { BatchJob.close() }, enabled = !BatchJob.running) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Atrás") }
                    Text(
                        when (BatchJob.phase) {
                            BatchJob.Phase.ANALYZE, BatchJob.Phase.PLAN -> "Procesar videos"
                            BatchJob.Phase.RUN -> "Procesando"
                            BatchJob.Phase.DONE -> "Resultado"
                        },
                        style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold
                    )
                }
                when (BatchJob.phase) {
                    BatchJob.Phase.ANALYZE -> Analyzing()
                    BatchJob.Phase.PLAN -> Plan()
                    BatchJob.Phase.RUN -> Queue()
                    BatchJob.Phase.DONE -> Summary(onBackups)
                }
            }
        }
    }
}

@Composable
private fun Analyzing() {
    Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Text("Revisando videos", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(12.dp))
        LinearProgressIndicator(progress = { BatchJob.analyzed.toFloat() / BatchJob.total.coerceAtLeast(1) }, modifier = Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)))
        Spacer(Modifier.height(8.dp))
        Text("${BatchJob.analyzed} de ${BatchJob.total} · ${BatchJob.title}", color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun Plan() {
    val ctx = LocalContext.current
    val items = BatchJob.items
    var open by remember { mutableStateOf<BatchAction?>(null) }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text("${BatchJob.title} · ${items.size} videos · ${formatSizeShort(items.sumOf { it.probe?.sizeBytes ?: 0 })}",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            val noIndex = items.count { "sin índice" in it.problems }
            val badAudio = items.count { it.problems.any { p -> p.startsWith("audio") } }
            val canShrink = items.count { it.action == BatchAction.CONVERT }
            Text("Problemas encontrados", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(6.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Chip("$noIndex sin índice", BRed); Chip("$badAudio audio no compatible", BOrange); Chip("$canShrink pueden pesar menos", BBlue)
            }
        }
        item { Text("Una sola acción por video", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        BatchAction.entries.forEach { act ->
            val group = items.filter { it.action == act }
            if (group.isEmpty()) return@forEach
            item(key = act.name) {
                val sel = group.count { it.selected }
                val saving = group.filter { it.selected && it.probe != null }.sumOf { (it.probe!!.sizeBytes - it.estimate).coerceAtLeast(0) }
                val color = when (act) { BatchAction.CONVERT -> BBlue; BatchAction.FIX -> BOrange; BatchAction.NONE -> BGreen }
                Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(18.dp))) {
                    Row(Modifier.fillMaxWidth().clickable { open = if (open == act) null else act }.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (act != BatchAction.NONE) Checkbox(
                            checked = sel == group.size,
                            onCheckedChange = { on -> group.forEach { it.selected = on } }
                        )
                        Column(Modifier.weight(1f).padding(start = 4.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text("${group.size}", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, color = color)
                                Spacer(Modifier.width(8.dp))
                                Text(act.label, fontWeight = FontWeight.SemiBold)
                            }
                            Text(
                                when (act) {
                                    BatchAction.CONVERT -> {
                                        val ni = group.count { "sin índice" in it.problems }; val ba = group.count { it.problems.any { p -> p.startsWith("audio") } }
                                        listOfNotNull(
                                            if (ni + ba > 0) "Incluye ${ni} sin índice y ${ba} con audio no compatible: se arreglan en el mismo paso" else null,
                                            "ahorras ≈ ${formatSizeShort(saving)}"
                                        ).joinToString(" · ")
                                    }
                                    BatchAction.FIX -> "Ya son HEVC/AV1: índice y audio a AAC, imagen idéntica"
                                    BatchAction.NONE -> "No se hace nada"
                                } + if (act != BatchAction.NONE && sel != group.size) " · $sel elegidos" else "",
                                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        Icon(if (open == act) Icons.Filled.ExpandLess else Icons.Filled.ExpandMore, null)
                    }
                    if (open == act) group.forEach { it2 ->
                        Row(Modifier.fillMaxWidth().clickable(enabled = act != BatchAction.NONE) { it2.selected = !it2.selected }.padding(horizontal = 10.dp, vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically) {
                            if (act != BatchAction.NONE) Checkbox(checked = it2.selected, onCheckedChange = { v -> it2.selected = v })
                            FileThumb(it2.path, false, modifier = Modifier.size(width = 48.dp, height = 34.dp).clip(RoundedCornerShape(8.dp)))
                            Spacer(Modifier.width(8.dp))
                            Column(Modifier.weight(1f)) {
                                Text(File(it2.path).name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                                Text(
                                    listOfNotNull(
                                        it2.probe?.let { p -> formatSizeShort(p.sizeBytes) },
                                        it2.problems.joinToString().ifEmpty { null },
                                        it2.extra?.let { e -> "$e: copia aparte" }
                                    ).joinToString(" · "),
                                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }
                    }
                }
            }
        }
        item {
            val sel = BatchJob.selected()
            val needed = sel.maxOfOrNull { it.estimate } ?: 0
            Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(18.dp)).padding(horizontal = 16.dp, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                KV("Formato final", "MP4 · HEVC + AAC")
                KV("Espacio libre necesario", "≈ ${formatSizeShort(needed + (300L shl 20))} a la vez")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Reemplazar originales", fontWeight = FontWeight.SemiBold)
                        Text("Solo si cada copia sale perfecta. Originales al respaldo 7 días.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Switch(checked = BatchJob.replace, onCheckedChange = { BatchJob.setReplace(ctx, it) })
                }
            }
        }
        item {
            val n = BatchJob.selected().size
            Button(onClick = { BatchJob.start(ctx) }, enabled = n > 0, modifier = Modifier.fillMaxWidth().height(52.dp)) {
                Text(if (n == 0) "Nada que procesar" else "Procesar $n ${if (n == 1) "video" else "videos"}", fontWeight = FontWeight.Bold)
            }
            Text("Toca un grupo para ver sus videos y quitar los que no quieras.", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))
        }
    }
}

@Composable
private fun Chip(t: String, c: Color) {
    Text(t, color = c, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold,
        modifier = Modifier.glass(RoundedCornerShape(10.dp)).padding(horizontal = 8.dp, vertical = 4.dp))
}

@Composable
private fun KV(k: String, v: String) {
    Row { Text(k, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f)); Text(v, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodySmall) }
}

@Composable
private fun Queue() {
    val ctx = LocalContext.current
    val sel = BatchJob.selected()
    val finished = sel.count { it.state == BatchState.DONE || it.state == BatchState.FAILED || it.state == BatchState.SKIPPED }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(18.dp)).padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row {
                    Text("$finished de ${sel.size}", fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                    if (BatchJob.running && finished > 0) {
                        val el = System.currentTimeMillis() - BatchJob.startedAt
                        Text("quedan ~${MediaUtil.fmtTime(el / finished * (sel.size - finished))}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                LinearProgressIndicator(progress = { finished.toFloat() / sel.size.coerceAtLeast(1) }, modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)))
                Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    Text("${BatchJob.done()} listos", color = BGreen, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                    Text("${BatchJob.failed()} fallaron", color = BRed, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                    Text("ahorrado ${formatSizeShort(BatchJob.saved())}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        BatchJob.pausedReason?.let { r -> item { Text(r, color = BOrange, fontWeight = FontWeight.SemiBold) } }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (BatchJob.running) {
                    OutlinedButton(onClick = { BatchJob.pauseRequested = true }, enabled = !BatchJob.pauseRequested, modifier = Modifier.weight(1f)) {
                        Text(if (BatchJob.pauseRequested) "Pausa al terminar este" else "Pausar")
                    }
                    OutlinedButton(onClick = { BatchJob.stop() }, modifier = Modifier.weight(1f),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = BRed)) { Text("Detener") }
                } else {
                    Button(onClick = { BatchJob.start(ctx) }, modifier = Modifier.weight(1f)) { Text("Continuar") }
                    OutlinedButton(onClick = { BatchJob.close() }, modifier = Modifier.weight(1f)) { Text("Cerrar") }
                }
            }
        }
        items(sel, key = { it.path }) { it2 -> QueueRow(it2) }
        item {
            Text("Sigue aunque salgas de la app. Se pausa sola si la batería baja de 20 % o falta espacio.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun QueueRow(it: BatchItem) {
    val (txt, color) = when (it.state) {
        BatchState.WAIT -> ("En espera · " + if (it.action == BatchAction.CONVERT) "Convertir a HEVC" else "Solo arreglar") to MaterialTheme.colorScheme.onSurfaceVariant
        BatchState.RUNNING -> "${it.step.label} · ${(it.progress * 100).toInt()} %" to MaterialTheme.colorScheme.primary
        BatchState.DONE -> "Listo · ${it.message} ✓" to BGreen
        BatchState.FAILED -> "Falló: ${it.message}" to BRed
        BatchState.SKIPPED -> "Se dejó igual: ${it.message}" to MaterialTheme.colorScheme.onSurfaceVariant
    }
    Row(Modifier.fillMaxWidth().glass(RoundedCornerShape(14.dp)).padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
        FileThumb(it.path, false, modifier = Modifier.size(width = 56.dp, height = 40.dp).clip(RoundedCornerShape(9.dp)))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(File(it.path).name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
            Text(txt, color = color, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold)
            if (it.state == BatchState.RUNNING) LinearProgressIndicator(progress = { it.progress }, modifier = Modifier.fillMaxWidth().padding(top = 4.dp).height(4.dp).clip(RoundedCornerShape(2.dp)))
        }
    }
}

@Composable
private fun Summary(onBackups: () -> Unit) {
    val ctx = LocalContext.current
    val failedItems = BatchJob.items.filter { it.state == BatchState.FAILED }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(18.dp)).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("${BatchJob.title} procesada", fontWeight = FontWeight.Bold)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.weight(1f)) { Big("${BatchJob.done()}", "listos y verificados", BGreen) }
                    Box(Modifier.weight(1f)) { Big("${BatchJob.failed()}", "fallaron (originales intactos)", BRed) }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.weight(1f)) { Big(formatSizeShort(BatchJob.saved()), "espacio ahorrado", MaterialTheme.colorScheme.primary) }
                    Box(Modifier.weight(1f)) { Big(MediaUtil.fmtTime(System.currentTimeMillis() - BatchJob.startedAt), "tiempo", MaterialTheme.colorScheme.onSurface) }
                }
            }
        }
        if (failedItems.isNotEmpty()) item {
            Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(18.dp)).padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Fallaron", fontWeight = FontWeight.SemiBold)
                failedItems.forEach { f -> Text("${File(f.path).name} · ${f.message}", style = MaterialTheme.typography.bodySmall) }
                TextButton(onClick = { BatchJob.start(ctx, retryFailed = true) }) { Text("Reintentar los que fallaron") }
            }
        }
        val same = BatchJob.items.filter { it.state == BatchState.SKIPPED }
        if (same.isNotEmpty()) item {
            Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(18.dp)).padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Se dejaron igual (${same.size})", fontWeight = FontWeight.SemiBold)
                Text("No tenían nada que arreglar; solo se iban a reducir y tu teléfono no pudo hacerlo completo.", style = MaterialTheme.typography.bodySmall)
                same.forEach { f -> Text("${File(f.path).name} · ${f.message}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }
        if (BatchJob.beside() > 0) item {
            Text("${BatchJob.beside()} copias quedaron junto a su original (tienen varios audios o subtítulos, o el nombre ya estaba ocupado).",
                color = BOrange, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodySmall)
        }
        item {
            Text("Los originales reemplazados están en Respaldo de conversiones 7 días; luego se borran solos. Si ya revisaste los videos, puedes vaciarlo antes.",
                style = MaterialTheme.typography.bodySmall)
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { BatchJob.close() }, modifier = Modifier.weight(1f)) { Text("Ver carpeta") }
                OutlinedButton(onClick = { BatchJob.close(); onBackups() }, modifier = Modifier.weight(1f)) { Text("Ver respaldo") }
            }
        }
    }
}

@Composable
private fun Big(n: String, label: String, c: Color) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(MaterialTheme.colorScheme.surface.copy(alpha = 0.4f)).padding(10.dp)) {
        Text(n, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, color = c)
        Text(label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
