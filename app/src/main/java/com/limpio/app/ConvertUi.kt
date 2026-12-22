package com.limpio.app

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Error
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private val CGreen = Color(0xFF1B7F4B)
private val COrange = Color(0xFFB35A00)
private val CRed = Color(0xFFC62828)

/** Pantalla de convertir (opciones, proceso y resultado). Se muestra sobre todo mientras hay un video elegido. */
@Composable
fun ConvertScreen(onPlay: (String) -> Unit, onBackups: () -> Unit) {
    val src = ConvertJob.target ?: return
    val ctx = LocalContext.current
    BackHandler { if (!ConvertJob.running) ConvertJob.close() }
    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Box(Modifier.fillMaxSize()) {
            GlassBackground()
            Column(Modifier.fillMaxSize().statusBarsPadding()) {
                Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = { if (!ConvertJob.running) ConvertJob.close() }, enabled = !ConvertJob.running) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, "Atrás")
                    }
                    Text(if (ConvertJob.running) "Convirtiendo" else "Convertir video", style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                }
                Column(
                    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    SourceCard(src, ConvertJob.probe)
                    val p = ConvertJob.probe
                    when {
                        ConvertJob.running || (ConvertJob.result != null && p != null) -> Progress(onPlay, onBackups)
                        ConvertJob.result != null -> ResultBox(false)
                        p == null -> Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
                        else -> Options(p)
                    }
                    Spacer(Modifier.height(24.dp))
                }
            }
        }
    }
}

@Composable
private fun SourceCard(src: String, p: VideoProbe?) {
    val ctx = LocalContext.current
    Row(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
        FileThumb(src, false, modifier = Modifier.size(width = 96.dp, height = 64.dp).clip(RoundedCornerShape(12.dp)))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(File(src).name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (p != null) {
                Text(
                    "${formatSize(ctx, p.sizeBytes)} · ${MediaUtil.fmtTime(p.durationMs)} · ${minOf(p.width, p.height)}p · ${codecName(p.videoMime)}",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (p.fragmented) Text("MP4 por fragmentos (sin índice)", style = MaterialTheme.typography.bodySmall, color = COrange, fontWeight = FontWeight.SemiBold)
                if (p.audioMime != null && !p.audioSupportedByPhone) Text(
                    "Audio ${MediaUtil.audioName(p.audioMime)}: el teléfono no lo trae" + if (p.audioSupportedByFfmpeg) " (se convierte con FFmpeg)" else "",
                    style = MaterialTheme.typography.bodySmall, color = CRed, fontWeight = FontWeight.SemiBold
                )
            }
        }
    }
}

private fun codecName(mime: String?) = when (mime) {
    "video/avc" -> "H.264"
    "video/hevc" -> "HEVC"
    "video/av01" -> "AV1"
    "video/x-vnd.on2.vp9" -> "VP9"
    "video/mp4v-es" -> "MPEG-4"
    null -> "sin video"
    else -> mime.removePrefix("video/").uppercase()
}

@Composable
private fun Options(p: VideoProbe) {
    val ctx = LocalContext.current
    val efficient = ConvertMath.alreadyEfficient(p)
    Text("Convertir a", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
    Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(6.dp)) {
        ConvertMode.entries.forEach { m ->
            val est = ConvertMath.estimateBytes(p, m)
            val saving = if (p.sizeBytes > 0) ((1 - est.toDouble() / p.sizeBytes) * 100).toInt() else 0
            val sel = ConvertJob.mode == m
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
                    .border(2.dp, if (sel) MaterialTheme.colorScheme.primary else Color.Transparent, RoundedCornerShape(16.dp))
                    .clickable { ConvertJob.mode = m }.padding(10.dp)
            ) {
                RadioButton(selected = sel, onClick = { ConvertJob.mode = m })
                Column(Modifier.weight(1f).padding(start = 4.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(m.label, fontWeight = FontWeight.SemiBold)
                        if (m == ConvertMode.HEVC && !efficient) {
                            Spacer(Modifier.width(8.dp))
                            Text("Recomendado", color = Color.White, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold,
                                modifier = Modifier.clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.primary).padding(horizontal = 8.dp, vertical = 2.dp))
                        }
                    }
                    Text(
                        when (m) {
                            ConvertMode.HEVC -> "Menor peso, alta calidad, funciona en casi todo"
                            ConvertMode.H264 -> "Máxima compatibilidad, incluso aparatos viejos"
                            ConvertMode.FIX -> "Índice y audio a AAC; la imagen queda idéntica"
                        },
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Text(
                        "≈ ${formatSize(ctx, est)}" + when {
                            m == ConvertMode.FIX -> " · rápido"
                            saving > 0 -> " · ahorras $saving %"
                            else -> " · no ahorra espacio"
                        },
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.SemiBold
                    )
                }
            }
        }
    }
    if (efficient) Text(
        "Este video ya está comprimido de forma eficiente: reconvertirlo bajaría la calidad sin ahorrar casi nada. Si solo falla el sonido o el índice, usa \"Solo arreglar\".",
        style = MaterialTheme.typography.bodySmall, color = COrange
    )
    if (p.audioMime != null && !p.audioSupportedByPhone && !p.audioSupportedByFfmpeg) Text(
        "El audio (${MediaUtil.audioName(p.audioMime)}) no se puede leer ni con FFmpeg: la conversión podría fallar.",
        style = MaterialTheme.typography.bodySmall, color = CRed
    )
    Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(horizontal = 16.dp, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Detail("Resolución", "Igual que el original (${minOf(p.width, p.height)}p)")
        Detail("Audio", "AAC 160 kbps")
        Detail("Se hace con", "El chip de video del teléfono")
    }
    val extra = ConvertJob.extraTracks
    if (extra != null) Text(
        "Este video trae $extra. La conversión conserva un solo audio y ningún subtítulo, así que el original NO se reemplazará: se crea una copia aparte.",
        style = MaterialTheme.typography.bodySmall, color = COrange, fontWeight = FontWeight.SemiBold
    )
    if (extra == null) Row(
        Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text("Reemplazar el original", fontWeight = FontWeight.SemiBold)
            Text("Solo si la copia sale perfecta. El original se guarda 7 días en el respaldo.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked = ConvertJob.replace, onCheckedChange = { ConvertJob.setReplace(ctx, it) })
    }
    Button(onClick = { ConvertJob.start(ctx) }, modifier = Modifier.fillMaxWidth().height(52.dp)) {
        Text("Convertir", fontWeight = FontWeight.Bold)
    }
    Text(
        if (ConvertJob.replace && extra == null) "Al terminar y verificar, la copia toma el nombre del original." else "Se crea \"${File(p.path).nameWithoutExtension} (convertido).mp4\". Tu original no se toca.",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth()
    )
}

@Composable
private fun Detail(k: String, v: String) {
    Row { Text(k, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall); Text(v, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodySmall) }
}

@Composable
private fun Progress(onPlay: (String) -> Unit, onBackups: () -> Unit) {
    Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        ConvertStep.entries.forEach { s ->
            val cur = ConvertJob.step
            val done = s.ordinal < cur.ordinal || (!ConvertJob.running && !ConvertJob.failed)
            Row(verticalAlignment = Alignment.Top) {
                when {
                    done -> Icon(Icons.Filled.CheckCircle, null, tint = CGreen, modifier = Modifier.size(22.dp))
                    s == cur && ConvertJob.running -> CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                    s == cur && ConvertJob.failed -> Icon(Icons.Filled.Error, null, tint = CRed, modifier = Modifier.size(22.dp))
                    else -> Icon(Icons.Filled.RadioButtonUnchecked, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(22.dp))
                }
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    val pct = (ConvertJob.progress * 100).toInt()
                    Text(s.label + if (s == cur && ConvertJob.running && (s == ConvertStep.CONVERT || s == ConvertStep.VERIFY)) " ($pct %)" else "",
                        fontWeight = FontWeight.SemiBold)
                    if (s == cur && ConvertJob.running && (s == ConvertStep.CONVERT || s == ConvertStep.VERIFY)) {
                        LinearProgressIndicator(progress = { ConvertJob.progress }, modifier = Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)))
                        if (s == ConvertStep.CONVERT && ConvertJob.progress > 0.03f) {
                            val elapsed = System.currentTimeMillis() - ConvertJob.startedAt
                            val left = (elapsed / ConvertJob.progress * (1 - ConvertJob.progress)).toLong()
                            Text("Quedan ~${MediaUtil.fmtTime(left)}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    if (s == ConvertStep.VERIFY) Text("Duración, cuadros, saltos y que suene", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
    if (ConvertJob.running) {
        Text("Puedes salir de la app: la conversión sigue y te avisa con una notificación.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        OutlinedButton(onClick = { ConvertJob.cancel() }, modifier = Modifier.fillMaxWidth()) { Text("Cancelar") }
    } else {
        ResultBox(true, onPlay, onBackups)
    }
}

@Composable
private fun ResultBox(afterRun: Boolean, onPlay: (String) -> Unit = {}, onBackups: () -> Unit = {}) {
    val ctx = LocalContext.current
    var restoreErr by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(if (ConvertJob.failed) Icons.Filled.Error else Icons.Filled.CheckCircle, null, tint = if (ConvertJob.failed) CRed else CGreen)
            Spacer(Modifier.width(8.dp))
            Text(if (ConvertJob.failed) "No se pudo convertir" else "Listo", fontWeight = FontWeight.Bold)
        }
        Text(ConvertJob.result.orEmpty())
        if (afterRun && !ConvertJob.failed) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ConvertJob.finalPath?.let { f -> Button(onClick = { ConvertJob.close(); onPlay(f) }, modifier = Modifier.weight(1f)) { Text("Ver video") } }
            if (ConvertJob.backupEntry != null) OutlinedButton(onClick = { restoreErr = ConvertJob.restoreLast(ctx) }, modifier = Modifier.weight(1f)) { Text("Restaurar original") }
        }
        if (afterRun && !ConvertJob.failed && ConvertJob.backupEntry != null)
            TextButton(onClick = { ConvertJob.close(); onBackups() }) { Text("Ver Respaldo de conversiones") }
        TextButton(onClick = { ConvertJob.close() }, modifier = Modifier.fillMaxWidth()) { Text("Cerrar") }
    }
    restoreErr?.let { e ->
        AlertDialog(onDismissRequest = { restoreErr = null }, title = { Text("No se pudo restaurar") }, text = { Text(e) },
            confirmButton = { TextButton(onClick = { restoreErr = null }) { Text("Entendido") } })
    }
}

/** Herramientas → Respaldo de conversiones. */
@Composable
fun BackupScreen(onExit: () -> Unit) {
    val ctx = LocalContext.current
    LaunchedEffect(Unit) { ConvertBackup.load(ctx); ConvertBackup.purge(ctx) }
    var confirmAll by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }
    BackHandler { onExit() }
    val fmt = remember { SimpleDateFormat("d MMM", Locale("es", "MX")) }
    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onExit) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Atrás") }
            Text("Respaldo de conversiones", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
        }
        LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                Text("Originales de videos convertidos. Se guardan 7 días por si algo no quedó bien, y luego se borran solos.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
            }
            item {
                Row(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(horizontal = 16.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("${ConvertBackup.entries.size} videos · ${formatSize(ctx, ConvertBackup.entries.sumOf { it.originalSize })}",
                        fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                    if (ConvertBackup.entries.isNotEmpty()) Button(onClick = { confirmAll = true },
                        colors = androidx.compose.material3.ButtonDefaults.buttonColors(containerColor = CRed, contentColor = Color.White)) { Text("Vaciar ahora") }
                }
            }
            item { TidyCard() }
            if (ConvertBackup.entries.isEmpty()) item {
                Text("No hay originales guardados.", color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(8.dp))
            }
            items(ConvertBackup.entries.sortedByDescending { it.savedAt }, key = { it.backup }) { e ->
                val daysLeft = ((e.expiresAt() - System.currentTimeMillis()) / 86_400_000L + 1).coerceAtLeast(0)
                Row(Modifier.fillMaxWidth().glass(RoundedCornerShape(16.dp)).padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    FileThumb(e.backup, false, modifier = Modifier.size(width = 64.dp, height = 44.dp).clip(RoundedCornerShape(10.dp)))
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(File(e.original).name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text("${formatSize(ctx, e.originalSize)} · convertido el ${fmt.format(Date(e.savedAt))} (ahora ${formatSize(ctx, e.convertedSize)})",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text("Se borra en $daysLeft ${if (daysLeft == 1L) "día" else "días"}", style = MaterialTheme.typography.bodySmall, color = COrange, fontWeight = FontWeight.SemiBold)
                    }
                    OutlinedButton(onClick = { msg = ConvertBackup.restore(ctx, e) ?: "Se restauró \"${File(e.original).name}\". La versión convertida quedó al lado como \"(convertido)\"." }) {
                        Text("Restaurar")
                    }
                }
            }
            item {
                Text("Restaurar regresa el original a su carpeta con su nombre. Vaciar los borra para siempre.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
    if (confirmAll) AlertDialog(
        onDismissRequest = { confirmAll = false },
        title = { Text("¿Vaciar el respaldo?") },
        text = { Text("Se borrarán para siempre los ${ConvertBackup.entries.size} originales guardados. Las versiones convertidas no se tocan.") },
        confirmButton = { TextButton(onClick = { confirmAll = false; val f = ConvertBackup.purge(ctx, all = true); msg = "Se liberaron ${formatSize(ctx, f)}" }) { Text("Vaciar", color = CRed) } },
        dismissButton = { TextButton(onClick = { confirmAll = false }) { Text("Cancelar") } }
    )
    msg?.let { m ->
        AlertDialog(onDismissRequest = { msg = null }, text = { Text(m) }, confirmButton = { TextButton(onClick = { msg = null }) { Text("Entendido") } })
    }
}
