package com.limpio.app

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Undo
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Compare
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.SwapHoriz
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import java.io.File
import kotlin.math.roundToInt

private val VRed = Color(0xFFC62828)
private val VOrange = Color(0xFFB35A00)
private val VGreen = Color(0xFF1B7F4B)

private fun rowBadge(r: VerifyRow): Pair<String, Color> = when {
    r.before == null -> "Falta en Antes" to VRed
    r.after == null -> "Falta en Después" to VRed
    r.score == null -> "No se pudo leer" to VOrange
    r.low -> "${(r.score * 100).roundToInt()} %" to VOrange
    else -> "${(r.score * 100).roundToInt()} %" to VGreen
}

/** Verificar pares ya guardados en Antes/Después. */
@Composable
fun VerifyScreen(vm: PairsViewModel) {
    val open = vm.verifyOpen
    if (open != null) VerifySide(vm, open) else VerifyList(vm)
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun VerifyList(vm: PairsViewModel) {
    val rows = vm.shownRows()
    val selecting = vm.verifySelection.isNotEmpty()
    var confirmDelete by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { vm.verifyBack() }) { Icon(if (selecting) Icons.Filled.Close else Icons.AutoMirrored.Filled.ArrowBack, "Atrás") }
            Text(
                if (selecting) "${vm.verifySelection.size} seleccionados" else "Verificar pares",
                style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f)
            )
            if (selecting) {
                TextButton(onClick = { vm.verifySelection = rows.map { it.key }.toSet() }) { Text("Todos") }
                IconButton(onClick = { confirmDelete = true }) { Icon(Icons.Filled.Delete, "Eliminar", tint = VRed) }
            }
        }
        Text(
            "${vm.beforeDir?.let { Protection.relative(it) }} ⇄ ${vm.afterDir?.let { Protection.relative(it) }}",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 16.dp)
        )
        Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Stat("${vm.verifyRows.count { !it.missing }}", "pares", MaterialTheme.colorScheme.primary, Modifier.weight(1f))
            Stat("${vm.verifyRows.count { it.low }}", "parecido bajo", VOrange, Modifier.weight(1f))
            Stat("${vm.verifyRows.count { it.missing }}", "sin pareja", VRed, Modifier.weight(1f))
        }
        Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            VerifyFilter.entries.forEach { f ->
                val n = when (f) {
                    VerifyFilter.ALL -> vm.verifyRows.size
                    VerifyFilter.LOW -> vm.verifyRows.count { it.low }
                    VerifyFilter.MISSING -> vm.verifyRows.count { it.missing }
                }
                FilterChip(selected = vm.verifyFilter == f, onClick = { vm.verifyFilter = f }, label = { Text("${f.label} ($n)") })
            }
        }
        Text(
            "Parecido bajo = menos de ${(PairsViewModel.LOW_SCORE * 100).roundToInt()} %. Mantén presionado para elegir varios.",
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp)
        )
        if (rows.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text("Nada en este filtro", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            return@Column
        }
        LazyColumn(contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxSize()) {
            items(rows, key = { it.key }) { r ->
                val sel = r.key in vm.verifySelection
                val (badge, color) = rowBadge(r)
                Row(
                    Modifier.fillMaxWidth().glass(RoundedCornerShape(16.dp))
                        .border(2.dp, if (sel) MaterialTheme.colorScheme.primary else if (r.low || r.missing) color.copy(alpha = 0.6f) else Color.Transparent, RoundedCornerShape(16.dp))
                        .combinedClickable(
                            onClick = {
                                if (selecting) vm.verifySelection = if (sel) vm.verifySelection - r.key else vm.verifySelection + r.key
                                else vm.verifyOpen = r.key
                            },
                            onLongClick = { vm.verifySelection = vm.verifySelection + r.key }
                        ).padding(8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    listOf(r.before, r.after).forEach { p ->
                        Box(Modifier.size(64.dp).clip(RoundedCornerShape(10.dp)).background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.06f))) {
                            if (p != null) FileThumb(p, false, modifier = Modifier.size(64.dp))
                        }
                        Spacer(Modifier.width(6.dp))
                    }
                    Spacer(Modifier.width(4.dp))
                    Column(Modifier.weight(1f)) {
                        Text(r.key, fontWeight = FontWeight.SemiBold)
                        Text(
                            badge, color = Color.White, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.padding(top = 4.dp).clip(RoundedCornerShape(8.dp)).background(color).padding(horizontal = 8.dp, vertical = 2.dp)
                        )
                    }
                    if (sel) Icon(Icons.Filled.CheckCircle, null, tint = MaterialTheme.colorScheme.primary)
                    else Icon(Icons.Filled.ChevronRight, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
    if (confirmDelete) DeletePairsDialog(vm.verifySelection.size, onDismiss = { confirmDelete = false }) {
        confirmDelete = false
        vm.deletePairs(vm.verifySelection)
    }
}

@Composable
private fun Stat(n: String, label: String, color: Color, modifier: Modifier) {
    Column(modifier.glass(RoundedCornerShape(14.dp)).padding(10.dp)) {
        Text(n, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, color = color)
        Text(label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun DeletePairsDialog(n: Int, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(if (n == 1) "¿Eliminar este par?" else "¿Eliminar $n pares?") },
        text = { Text("Se borrarán para siempre ${if (n == 1) "las dos imágenes" else "${n * 2} imágenes"} (Antes y Después). No hay papelera.") },
        confirmButton = { TextButton(onClick = onConfirm) { Text("Eliminar", color = VRed, fontWeight = FontWeight.Bold) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancelar") } }
    )
}

@Composable
private fun VerifySide(vm: PairsViewModel, key: String) {
    val rows = vm.shownRows().ifEmpty { vm.verifyRows }
    val start = rows.indexOfFirst { it.key == key }.coerceAtLeast(0)
    val pager = rememberPagerState(initialPage = start) { rows.size }
    var comparing by remember { mutableStateOf<VerifyRow?>(null) }
    var zoom by remember { mutableStateOf<String?>(null) }
    var confirmDelete by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(pager.currentPage) { rows.getOrNull(pager.currentPage)?.let { if (it.key != vm.verifyOpen) vm.verifyOpen = it.key } }
    BackHandler(enabled = comparing != null || zoom != null) { comparing = null; zoom = null }

    comparing?.let { r ->
        ComparePaths(r.before!!, r.after!!, onClose = { comparing = null })
        return
    }
    zoom?.let { p -> ZoomImage(p) { zoom = null }; return }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { vm.verifyOpen = null }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Lista") }
            Text(rows.getOrNull(pager.currentPage)?.key.orEmpty(), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            Text("${pager.currentPage + 1} de ${rows.size}", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(end = 12.dp))
        }
        HorizontalPager(pager, modifier = Modifier.fillMaxSize(), key = { rows[it].key }) { page ->
            val r = rows[page]
            val (badge, color) = rowBadge(r)
            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Desliza para el siguiente", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
                    Text(
                        if (r.score != null && !r.missing) "$badge parecidas" else badge, color = Color.White, fontWeight = FontWeight.Bold,
                        style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.clip(RoundedCornerShape(10.dp)).background(color).padding(horizontal = 10.dp, vertical = 4.dp)
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    listOf("ANTES" to r.before, "DESPUÉS" to r.after).forEach { (label, p) ->
                        Column(Modifier.weight(1f)) {
                            Box(
                                Modifier.fillMaxWidth().aspectRatio(3f / 4f).clip(RoundedCornerShape(16.dp))
                                    .background(Color(0x22000000)).clickable(enabled = p != null) { zoom = p }
                            ) {
                                if (p != null) AsyncImage(model = File(p), contentDescription = null, contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
                                else Text("Falta", Modifier.align(Alignment.Center), color = VRed, fontWeight = FontWeight.Bold)
                                Text(
                                    label, color = Color.White, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelMedium,
                                    modifier = Modifier.padding(8.dp).clip(RoundedCornerShape(10.dp)).background(Color(0xAA000000)).padding(horizontal = 10.dp, vertical = 3.dp)
                                )
                            }
                            if (p != null) PairImageInfo(p)
                        }
                    }
                }
                Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp))) {
                    if (!r.missing) {
                        ActionRow(Icons.Filled.SwapHoriz, "Intercambiar Antes y Después", "Si quedaron al revés", MaterialTheme.colorScheme.primary) { vm.swapPair(r.key) }
                        ActionRow(Icons.Filled.Compare, "Comparar", "Deslizar, parpadeo o diferencias", MaterialTheme.colorScheme.primary) { comparing = r }
                    }
                    ActionRow(Icons.AutoMirrored.Filled.Undo, "Deshacer este par", "Regresan a la carpeta de imágenes para emparejarlas de nuevo", VOrange) { vm.undoPair(r.key) }
                    ActionRow(Icons.Filled.Delete, "Eliminar par", "Borra las dos imágenes para siempre", VRed, red = true) { confirmDelete = r.key }
                }
                Text("Toca una imagen para verla en grande con zoom.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())
                Spacer(Modifier.height(24.dp))
            }
        }
    }
    confirmDelete?.let { k ->
        DeletePairsDialog(1, onDismiss = { confirmDelete = null }) { confirmDelete = null; vm.deletePairs(listOf(k)) }
    }
}

@Composable
private fun PairImageInfo(path: String) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val info by androidx.compose.runtime.produceState("", path) {
        value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val o = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
            android.graphics.BitmapFactory.decodeFile(path, o)
            "${File(path).name} · ${o.outWidth}×${o.outHeight} · ${formatSize(ctx, File(path).length())}"
        }
    }
    Text(info, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp))
}

@Composable
private fun ActionRow(icon: ImageVector, title: String, sub: String, tint: Color, red: Boolean = false, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = tint)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.SemiBold, color = if (red) VRed else MaterialTheme.colorScheme.onSurface)
            Text(sub, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** Imagen a pantalla completa con zoom (pellizcar) y arrastre. */
@Composable
private fun ZoomImage(path: String, onClose: () -> Unit) {
    var scale by remember { mutableFloatStateOf(1f) }
    var offset by remember { mutableStateOf(Offset.Zero) }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AsyncImage(
            model = File(path), contentDescription = null, contentScale = ContentScale.Fit,
            modifier = Modifier.fillMaxSize()
                .pointerInput(Unit) {
                    detectTransformGestures { _, pan, z, _ ->
                        scale = (scale * z).coerceIn(1f, 8f)
                        offset = if (scale == 1f) Offset.Zero else offset + pan
                    }
                }
                .graphicsLayer { scaleX = scale; scaleY = scale; translationX = offset.x; translationY = offset.y }
        )
        IconButton(onClick = onClose, modifier = Modifier.padding(8.dp)) { Icon(Icons.Filled.Close, "Cerrar", tint = Color.White) }
    }
}
