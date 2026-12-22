package com.limpio.app

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** Un original con sus copias "(convertido)" en la misma carpeta. */
data class TidyGroup(val original: String, val copies: List<String>)

/** Reglas puras (se prueban en cada compilación). */
object TidyRules {
    private val SUFFIX = Regex("""( \(convertido\)( \d+)?)+$""")

    /** Agrupa los nombres de UNA carpeta. Sin original, o con varios posibles, no se toca nada. */
    fun groups(names: List<String>): List<TidyGroup> {
        fun base(n: String) = n.substringBeforeLast('.')
        val (copies, rest) = names.filter { FileTypes.kindOf(it) == FileKind.VIDEO }.partition { SUFFIX.containsMatchIn(base(it)) }
        val originals = rest.groupBy { base(it).lowercase() }
        return copies.groupBy { base(it).replace(SUFFIX, "").lowercase() }.mapNotNull { (b, c) ->
            originals[b]?.singleOrNull()?.let { TidyGroup(it, c.sorted()) }
        }
    }
}

/**
 * Deja un solo video por cada original que quedó con su copia "(convertido)" al lado.
 * Se queda la copia solo si está completa (ni un cuadro menos); si no, se queda el original.
 * Lo que sobra va al Respaldo 7 días: aquí no se borra nada.
 */
object TidyJob {
    var groups by mutableStateOf<List<Pair<File, TidyGroup>>>(emptyList())
        private set
    var searching by mutableStateOf(false)
        private set
    var running by mutableStateOf(false)
        private set
    var done by mutableIntStateOf(0)
        private set
    var total by mutableIntStateOf(0)
        private set
    var result by mutableStateOf<String?>(null)
        private set

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var job: Job? = null

    fun search() {
        if (searching || running) return
        searching = true
        scope.launch {
            groups = withContext(Dispatchers.IO) {
                File(Protection.rootPath).walkTopDown()
                    .onEnter { !it.name.startsWith(".") && !Protection.isHiddenSystem(it.absolutePath) }
                    .filter { it.isDirectory }
                    .flatMap { d -> TidyRules.groups(d.list().orEmpty().toList()).map { d to it } }
                    .toList()
            }
            searching = false
        }
    }

    fun cancel() { job?.cancel() }

    fun start(ctx: Context) {
        if (running || ConvertJob.running || BatchJob.running || groups.isEmpty()) return
        val app = ctx.applicationContext
        val list = groups
        running = true; done = 0; total = list.size; result = null
        runCatching { androidx.core.content.ContextCompat.startForegroundService(app, Intent(app, ConvertService::class.java)) }
        job = scope.launch {
            var converted = 0; var original = 0; var untouched = 0
            try {
                for ((dir, g) in list) {
                    ensureActive()
                    when (withContext(Dispatchers.IO) { runCatching { tidy(app, dir, g) }.getOrNull() }) {
                        true -> converted++
                        false -> original++
                        null -> untouched++
                    }
                    done++
                }
            } finally {
                running = false
                result = "Se quedó la versión convertida en $converted y el original en $original." +
                    (if (untouched > 0) " $untouched se dejaron igual (varios audios, subtítulos o no se pudieron leer)." else "") +
                    (if (done < total) " Faltan ${total - done}: toca Ordenar para seguir." else "") +
                    " Lo que sobraba está en Respaldo 7 días."
                runCatching { app.stopService(Intent(app, ConvertService::class.java)) }
                ConvertService.notifyDone(app, false, result, title = "Copias ordenadas")
                StorageChanges.bump()
                search()
            }
        }
    }

    /** true = quedó la convertida, false = quedó el original, null = no se tocó. */
    private fun tidy(ctx: Context, dir: File, g: TidyGroup): Boolean? {
        val original = File(dir, g.original)
        val copies = g.copies.map { File(dir, it) }.filter { it.isFile }.sortedBy { it.length() }
        if (!original.isFile || copies.isEmpty()) return null
        // Tiene pistas que la copia no conserva: las dos se guardaron a propósito.
        if (ConvertCore.countExtra(original.absolutePath) != null) return null
        val p = VideoConvert.probe(ctx, original.absolutePath)
        val broken = BatchRules.problems(p).isNotEmpty()
        val good = copies.firstOrNull { (broken || it.length() < original.length()) && VideoConvert.verify(ctx, p, it, exact = true) == null }
        // Primero se apartan las copias que sobran; el original se cambia al final.
        val moved = ArrayList<String>()
        for (c in copies) if (c != good && ConvertBackup.moveIn(ctx, c, original, original.length()) != null) moved += c.absolutePath
        if (good != null) moved += listOf(ConvertCore.save(ctx, original, good, replace = true, extraTracks = null).first, good.absolutePath, original.absolutePath)
        FileOps.rescan(ctx, moved)
        return good != null
    }
}

@Composable
fun TidyCard() {
    val ctx = LocalContext.current
    LaunchedEffect(Unit) { TidyJob.search() }
    if (TidyJob.groups.isEmpty() && TidyJob.result == null && !TidyJob.running) return
    Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (TidyJob.running) {
            Text("Ordenando ${TidyJob.done} de ${TidyJob.total}", fontWeight = FontWeight.SemiBold)
            LinearProgressIndicator(progress = { TidyJob.done.toFloat() / TidyJob.total.coerceAtLeast(1) }, modifier = Modifier.fillMaxWidth())
            TextButton(onClick = { TidyJob.cancel() }) { Text("Detener") }
        } else {
            TidyJob.result?.let { Text(it) }
            if (TidyJob.groups.isNotEmpty()) {
                Text("${TidyJob.groups.size} videos tienen su copia \"(convertido)\" al lado", fontWeight = FontWeight.SemiBold)
                Text("Se compara cada par y queda uno solo: la copia si está completa, o el original si le falta algo. " +
                    "El otro pasa a este respaldo 7 días.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = { TidyJob.start(ctx) }, enabled = !BatchJob.running && !ConvertJob.running, modifier = Modifier.fillMaxWidth()) {
                    Text("Ordenar automáticamente")
                }
            }
        }
    }
}
