package com.limpio.app

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Compare
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.SwapHoriz
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.exifinterface.media.ExifInterface
import coil3.compose.AsyncImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.io.File
import kotlin.math.abs
import kotlin.math.roundToInt

private val PairGreen = Color(0xFF1B7F4B)
private val PairOrange = Color(0xFFB35A00)
private val PairRed = Color(0xFFC62828)

private fun scoreColor(s: Float) = when {
    s >= 0.90f -> PairGreen
    s >= 0.70f -> Color(0xFF2E7D9A)
    else -> PairOrange
}

/** Emparejar imágenes Antes/Después (Herramientas). */
@Composable
fun PairsScreen(vm: PairsViewModel, onExit: () -> Unit) {
    var comparing by remember { mutableStateOf(false) }
    BackHandler {
        when {
            comparing -> comparing = false
            vm.aloneOpen != null -> vm.aloneOpen = null
            vm.phase == PairsPhase.SCANNING || vm.phase == PairsPhase.VERIFY_LOADING -> vm.cancel()
            vm.phase == PairsPhase.VERIFY -> vm.verifyBack()
            vm.phase == PairsPhase.REVIEW -> vm.restartSetup()
            else -> onExit()
        }
    }
    Box(Modifier.fillMaxSize().statusBarsPadding()) {
        when (vm.phase) {
            PairsPhase.SETUP, PairsPhase.DONE -> PairsSetup(vm, onExit)
            PairsPhase.SCANNING, PairsPhase.VERIFY_LOADING -> PairsScanning(vm)
            PairsPhase.VERIFY -> VerifyScreen(vm)
            PairsPhase.REVIEW -> {
                val open = vm.aloneOpen
                when {
                    comparing && vm.current() != null -> PairsCompare(vm) { comparing = false }
                    open != null -> AloneReview(vm, open)
                    else -> PairsReview(vm, onCompare = { comparing = true })
                }
            }
        }
    }
}

@Composable
private fun PairsHeader(title: String, onBack: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Atrás") }
        Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
    }
}

// ---------------------------------------------------------------- Configurar

@Composable
private fun PairsSetup(vm: PairsViewModel, onExit: () -> Unit) {
    var pick by remember { mutableStateOf<String?>(null) } // "carpeta" | "antes" | "despues"
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        PairsHeader("Emparejar imágenes", onExit)
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(
                "Encuentra la pareja de cada imagen aunque cambie de tamaño o tenga retoques. Cada imagen tiene un solo par. " +
                    "Al confirmar, una va a Antes y otra a Después con el mismo nombre.",
                color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium
            )
            Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp))) {
                SetupRow("Carpeta de imágenes", vm.folder?.let { Protection.relative(it).ifEmpty { "Almacenamiento" } } ?: "Toca para elegir",
                    vm.folder?.let { "${vm.imageCount} imágenes sueltas" } ?: "Cualquier carpeta") { pick = "carpeta" }
                if (vm.folder != null) {
                    SetupRow("Carpeta Antes", vm.beforeDir?.let { Protection.relative(it) } ?: "", "Se crea si no existe · siguiente: ${PairMath.numberName(vm.nextNumber, "jpg")}") { pick = "antes" }
                    SetupRow("Carpeta Después", vm.afterDir?.let { Protection.relative(it) } ?: "", "Mismo nombre que su par") { pick = "despues" }
                }
            }
            Column(Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Parecido mínimo", fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                    Text("${(vm.threshold * 100).roundToInt()} %", style = MaterialTheme.typography.titleLarge,
                        color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold)
                }
                Slider(value = vm.threshold, onValueChange = { vm.changeThreshold((it * 100).roundToInt() / 100f) }, valueRange = 0.30f..1f)
                Row {
                    Text("30 % · acepta mucho retoque", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
                    Text("100 % · idénticas", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Spacer(Modifier.height(6.dp))
                Text("Los pares por debajo de 70 %, o con otra candidata casi igual de parecida, salen como dudosos.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Row(
                Modifier.fillMaxWidth().glass(RoundedCornerShape(20.dp)).padding(horizontal = 16.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Sugerir cuál es Antes (la más vieja)", modifier = Modifier.weight(1f))
                Switch(checked = vm.suggestOlder, onCheckedChange = { vm.changeSuggest(it) })
            }
            vm.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            Button(
                onClick = { vm.start() }, enabled = vm.folder != null && vm.imageCount >= 2,
                modifier = Modifier.fillMaxWidth().height(52.dp)
            ) {
                Icon(Icons.Filled.Search, null); Spacer(Modifier.width(8.dp)); Text("Buscar pares", fontWeight = FontWeight.Bold)
            }
            if (vm.beforeCount() > 0) OutlinedButton(onClick = { vm.startVerify() }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                Icon(Icons.Filled.Compare, null); Spacer(Modifier.width(8.dp)); Text("Verificar pares ya hechos")
            }
            Text("No se borra nada: las imágenes solo se mueven. Lo que marques como \"no es par\" o \"sin par\" se recuerda.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(24.dp))
        }
    }
    pick?.let { what ->
        FolderPickerDialog(onDismiss = { pick = null }) { p ->
            pick = null
            when (what) {
                "carpeta" -> vm.chooseFolder(p)
                "antes" -> vm.chooseBefore(p)
                else -> vm.chooseAfter(p)
            }
        }
    }
}

@Composable
private fun SetupRow(label: String, value: String, note: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(36.dp).clip(RoundedCornerShape(10.dp)).background(MaterialTheme.colorScheme.primaryContainer), contentAlignment = Alignment.Center) {
            Icon(Icons.Filled.Folder, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(value, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(note, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Icon(Icons.Filled.ChevronRight, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

// ---------------------------------------------------------------- Buscando

@Composable
private fun PairsScanning(vm: PairsViewModel) {
    Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(if (vm.phase == PairsPhase.VERIFY_LOADING) "Revisando pares" else "Buscando pares", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(16.dp))
        LinearProgressIndicator(progress = { vm.progress }, modifier = Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)))
        Spacer(Modifier.height(10.dp))
        Text(vm.progressText, color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center)
        Spacer(Modifier.height(6.dp))
        Text("La segunda vez es mucho más rápido: las huellas de cada imagen se recuerdan.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center)
        Spacer(Modifier.height(20.dp))
        OutlinedButton(onClick = { vm.cancel() }) { Text("Cancelar") }
    }
}

// ---------------------------------------------------------------- Revisar

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun PairsReview(vm: PairsViewModel, onCompare: () -> Unit) {
    val p = vm.current()
    Column(Modifier.fillMaxSize()) {
        PairsHeader(if (vm.manual != null) "Par elegido a mano" else "Emparejar") { vm.restartSetup() }
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            FilterChip(selected = vm.tab == PairsTab.REVIEW, onClick = { vm.tab = PairsTab.REVIEW; vm.prepareSide() }, label = { Text("Por revisar (${vm.reviewCount()})") })
            FilterChip(selected = vm.tab == PairsTab.DOUBT, onClick = { vm.tab = PairsTab.DOUBT; vm.prepareSide() }, label = { Text("Dudosos (${vm.doubtCount()})") })
            FilterChip(selected = vm.tab == PairsTab.ALONE, onClick = { vm.tab = PairsTab.ALONE }, label = { Text("Sin par (${vm.aloneList().size})") })
        }
        Text(
            "${vm.confirmed} confirmados en esta sesión" + if (vm.lastName.isNotEmpty()) " · último: ${vm.lastName}" else "",
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp)
        )
        if (vm.tab == PairsTab.ALONE && vm.manual == null) {
            AloneGrid(vm)
            return@Column
        }
        if (p == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text(
                    if (vm.tab == PairsTab.DOUBT) "No quedan dudosos" else "No quedan pares por revisar.\nRevisa \"Dudosos\" y \"Sin par\".",
                    textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            return@Column
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "${(p.score * 100).roundToInt()} % parecidas",
                    color = Color.White, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelLarge,
                    modifier = Modifier.clip(RoundedCornerShape(10.dp)).background(scoreColor(p.score)).padding(horizontal = 10.dp, vertical = 4.dp)
                )
                Spacer(Modifier.width(8.dp))
                if (p.doubtful) Text("dudoso", color = PairOrange, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                listOf(p.a, p.b).forEachIndexed { side, idx ->
                    val isBefore = vm.beforeSide == side
                    Column(Modifier.weight(1f)) {
                        Box(
                            Modifier.fillMaxWidth().aspectRatio(3f / 4f).clip(RoundedCornerShape(16.dp))
                                .border(3.dp, if (isBefore) MaterialTheme.colorScheme.primary else Color.Transparent, RoundedCornerShape(16.dp))
                                .background(Color(0x22000000))
                                .combinedClickable(onClick = { vm.swapSide(side) }, onLongClick = onCompare)
                        ) {
                            AsyncImage(model = File(vm.pathOf(idx)), contentDescription = null, contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
                            Text(
                                if (isBefore) "ANTES" else "DESPUÉS", color = Color.White, fontWeight = FontWeight.Bold,
                                style = MaterialTheme.typography.labelMedium,
                                modifier = Modifier.padding(8.dp).clip(RoundedCornerShape(10.dp))
                                    .background(if (isBefore) MaterialTheme.colorScheme.primary else Color(0xAA000000))
                                    .padding(horizontal = 10.dp, vertical = 3.dp)
                            )
                        }
                        ImageInfo(vm.pathOf(idx))
                    }
                }
            }
            Row(
                Modifier.fillMaxWidth().glass(RoundedCornerShape(14.dp)).padding(10.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center
            ) {
                Icon(Icons.Filled.SwapHoriz, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text("Toca una imagen para marcarla como Antes · mantén presionado para comparar", style = MaterialTheme.typography.bodySmall)
            }
            val bExt = File(vm.pathOf(if (vm.beforeSide == 0) p.a else p.b)).extension
            val aExt = File(vm.pathOf(if (vm.beforeSide == 0) p.b else p.a)).extension
            Text(
                "Se guardarán como Antes/${PairMath.numberName(vm.nextNumber, bExt)} y Después/${PairMath.numberName(vm.nextNumber, aExt)}",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth()
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { vm.notPair() }, modifier = Modifier.weight(1f)) { Text("No es par", maxLines = 1) }
                OutlinedButton(onClick = { vm.skip() }, modifier = Modifier.weight(1f)) { Text("Saltar", maxLines = 1) }
                Button(onClick = { vm.confirm() }, modifier = Modifier.weight(1.3f)) { Text("Confirmar", fontWeight = FontWeight.Bold, maxLines = 1) }
            }
            TextButton(onClick = onCompare, modifier = Modifier.fillMaxWidth()) {
                Icon(Icons.Filled.Compare, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("Comparar")
            }
            val safe = vm.safeCount()
            if (vm.tab == PairsTab.REVIEW && vm.manual == null && safe > 0) {
                TextButton(onClick = { vm.confirmSafe() }, enabled = !vm.busy, modifier = Modifier.fillMaxWidth()) {
                    Text(if (vm.busy) vm.progressText else "Confirmar todos los de 95 % o más ($safe) con la sugerencia", textAlign = TextAlign.Center)
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}

@Composable
private fun ImageInfo(path: String) {
    val ctx = LocalContext.current
    val info by produceState("", path) {
        value = withContext(Dispatchers.IO) {
            val f = File(path)
            val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeFile(path, o)
            "${o.outWidth}×${o.outHeight} · ${formatSize(ctx, f.length())}\n${formatDate(f.lastModified())}"
        }
    }
    Text(File(path).name, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold, maxLines = 1,
        overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 6.dp))
    Text(info, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

// ---------------------------------------------------------------- Comparar

private enum class CompareMode(val label: String) { SLIDE("Deslizar"), BLINK("Parpadeo"), DIFF("Diferencias") }

@Composable
private fun PairsCompare(vm: PairsViewModel, onClose: () -> Unit) {
    val p = vm.current() ?: return
    val before = vm.pathOf(if (vm.beforeSide == 0) p.a else p.b)
    val after = vm.pathOf(if (vm.beforeSide == 0) p.b else p.a)
    ComparePaths(before, after, onClose) {
        OutlinedButton(onClick = { onClose(); vm.notPair() }, modifier = Modifier.weight(1f)) { Text("No es par") }
        Button(onClick = { onClose(); vm.confirm() }, modifier = Modifier.weight(1f)) { Text("Confirmar", fontWeight = FontWeight.Bold) }
    }
}

/** Comparar dos imágenes al mismo tamaño: deslizar, parpadeo o diferencias. */
@Composable
fun ComparePaths(before: String, after: String, onClose: () -> Unit, actions: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit = {}) {
    var mode by remember { mutableStateOf(CompareMode.SLIDE) }
    var split by remember { mutableFloatStateOf(0.5f) }
    var showAfter by remember { mutableStateOf(false) }
    val pair by produceState<Pair<Bitmap, Bitmap>?>(null, before, after) {
        value = withContext(Dispatchers.IO) { loadSameSize(before, after, 1400) }
    }
    val diff by produceState<Bitmap?>(null, pair, mode) {
        if (mode == CompareMode.DIFF) pair?.let { (a, b) -> value = withContext(Dispatchers.Default) { diffBitmap(a, b) } }
    }
    LaunchedEffect(mode) {
        while (mode == CompareMode.BLINK) { delay(650); showAfter = !showAfter }
    }
    Column(Modifier.fillMaxSize()) {
        PairsHeader("Comparar", onClose)
        BoxWithConstraints(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 16.dp), contentAlignment = Alignment.Center) {
            val bm = pair
            if (bm == null) CircularProgressIndicator()
            else {
                val (a, b) = bm
                val ratio = a.width.toFloat() / a.height
                Box(
                    Modifier.fillMaxWidth().aspectRatio(ratio, matchHeightConstraintsFirst = ratio < 0.8f).clip(RoundedCornerShape(18.dp))
                        .pointerInput(mode) {
                            if (mode == CompareMode.SLIDE) detectHorizontalDragGestures { ch, dx ->
                                ch.consume(); split = (split + dx / size.width).coerceIn(0f, 1f)
                            }
                        }
                ) {
                    when (mode) {
                        CompareMode.SLIDE -> {
                            Image(b.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds)
                            Image(
                                a.asImageBitmap(), null,
                                Modifier.fillMaxSize().clipFraction(split), contentScale = ContentScale.FillBounds
                            )
                            BoxWithConstraints(Modifier.fillMaxSize()) {
                                val x = (constraints.maxWidth * split).roundToInt()
                                Box(Modifier.offset { IntOffset(x - 2, 0) }.width(3.dp).fillMaxHeight().background(Color.White))
                                Box(
                                    Modifier.align(Alignment.CenterStart).offset { IntOffset(x - 54, 0) }.size(36.dp)
                                        .clip(CircleShape).background(Color.White),
                                    contentAlignment = Alignment.Center
                                ) { Icon(Icons.Filled.SwapHoriz, null, tint = Color.Black) }
                            }
                        }
                        CompareMode.BLINK -> Image((if (showAfter) b else a).asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds)
                        CompareMode.DIFF -> {
                            Image(a.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds, alpha = 0.45f)
                            diff?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds) }
                        }
                    }
                    val label = when (mode) {
                        CompareMode.SLIDE -> null
                        CompareMode.BLINK -> if (showAfter) "DESPUÉS" else "ANTES"
                        CompareMode.DIFF -> "En rojo: lo que cambió"
                    }
                    if (mode == CompareMode.SLIDE) {
                        CompareTag("ANTES", Modifier.align(Alignment.TopStart))
                        CompareTag("DESPUÉS", Modifier.align(Alignment.TopEnd))
                    } else label?.let { CompareTag(it, Modifier.align(Alignment.TopStart)) }
                }
            }
        }
        Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            CompareMode.entries.forEach { m -> FilterChip(selected = mode == m, onClick = { mode = m }, label = { Text(m.label) }) }
        }
        Text(
            "Las dos se muestran al mismo tamaño aunque tengan distinta resolución.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(start = 16.dp, end = 16.dp, bottom = 8.dp)
        )
        Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), content = actions)
    }
}

/** Recorta a la parte izquierda (fracción del ancho). */
private fun Modifier.clipFraction(f: Float): Modifier = this.drawWithContent {
    clipRect(right = size.width * f) { this@drawWithContent.drawContent() }
}

@Composable
private fun CompareTag(text: String, modifier: Modifier) {
    Text(
        text, color = Color.White, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelMedium,
        modifier = modifier.padding(10.dp).clip(RoundedCornerShape(10.dp)).background(Color(0xAA000000)).padding(horizontal = 10.dp, vertical = 3.dp)
    )
}

/** Decodifica las dos, aplica la rotación EXIF y las deja del mismo tamaño (el de la primera). */
private fun loadSameSize(a: String, b: String, maxSide: Int): Pair<Bitmap, Bitmap>? {
    val ba = decodeOriented(a, maxSide) ?: return null
    val bb = decodeOriented(b, maxSide) ?: return null
    val scaled = if (bb.width == ba.width && bb.height == ba.height) bb else Bitmap.createScaledBitmap(bb, ba.width, ba.height, true)
    return ba to scaled
}

private fun decodeOriented(path: String, maxSide: Int): Bitmap? = try {
    val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(path, o)
    var s = 1
    while (maxOf(o.outWidth, o.outHeight) / (s * 2) >= maxSide) s *= 2
    val bm = BitmapFactory.decodeFile(path, BitmapFactory.Options().apply { inSampleSize = s })
    val rot = try { ExifInterface(path).rotationDegrees } catch (e: Exception) { 0 }
    if (bm == null || rot == 0) bm else Bitmap.createBitmap(bm, 0, 0, bm.width, bm.height, Matrix().apply { postRotate(rot.toFloat()) }, true)
} catch (e: Throwable) { null }

/** Marca en rojo los píxeles que cambian bastante entre las dos. */
private fun diffBitmap(a: Bitmap, b: Bitmap): Bitmap {
    val w = a.width; val h = a.height
    val pa = IntArray(w * h); val pb = IntArray(w * h)
    a.getPixels(pa, 0, w, 0, 0, w, h); b.getPixels(pb, 0, w, 0, 0, w, h)
    val out = IntArray(w * h)
    for (i in pa.indices) {
        val x = pa[i]; val y = pb[i]
        val d = abs(((x shr 16) and 255) - ((y shr 16) and 255)) + abs(((x shr 8) and 255) - ((y shr 8) and 255)) + abs((x and 255) - (y and 255))
        out[i] = if (d > 90) 0xCCFF1744.toInt() else 0
    }
    return Bitmap.createBitmap(out, w, h, Bitmap.Config.ARGB_8888)
}

// ---------------------------------------------------------------- Sin par

@Composable
private fun AloneGrid(vm: PairsViewModel) {
    val list = vm.aloneList()
    if (list.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text("Todas las imágenes tienen par o ya las revisaste", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        return
    }
    LazyVerticalGrid(
        columns = GridCells.Adaptive(104.dp), contentPadding = PaddingValues(12.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp),
        modifier = Modifier.fillMaxSize()
    ) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Text("Sin par seguro. Toca una para revisarla y elegir su pareja a mano.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        items(list, key = { it }) { i ->
            FileThumb(vm.pathOf(i), false, modifier = Modifier.fillMaxWidth().aspectRatio(1f).clip(RoundedCornerShape(12.dp)).clickable { vm.aloneOpen = i })
        }
    }
}

@Composable
private fun AloneReview(vm: PairsViewModel, i: Int) {
    var all by remember(i) { mutableStateOf(false) }
    var marked by remember(i) { mutableStateOf<Int?>(null) }
    val cands by produceState<List<Pair<Int, Float>>>(emptyList(), i, all) {
        value = withContext(Dispatchers.Default) { vm.candidatesFor(i, all) }
    }
    Column(Modifier.fillMaxSize()) {
        PairsHeader(File(vm.pathOf(i)).name) { vm.aloneOpen = null }
        LazyVerticalGrid(
            columns = GridCells.Fixed(3), contentPadding = PaddingValues(12.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp),
            modifier = Modifier.weight(1f)
        ) {
            item(span = { GridItemSpan(maxLineSpan) }) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.width(110.dp).aspectRatio(3f / 4f).clip(RoundedCornerShape(14.dp)).background(Color(0x22000000))) {
                        AsyncImage(model = File(vm.pathOf(i)), contentDescription = null, contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        ImageInfo(vm.pathOf(i))
                        Spacer(Modifier.height(6.dp))
                        Text(
                            if (all) "Todas las que siguen sueltas, de más a menos parecida:" else "Las más parecidas. Revísala y elige su par a mano:",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
            }
            items(cands, key = { it.first }) { (j, s) ->
                Box(
                    Modifier.aspectRatio(1f).clip(RoundedCornerShape(12.dp))
                        .border(3.dp, if (marked == j) MaterialTheme.colorScheme.primary else Color.Transparent, RoundedCornerShape(12.dp))
                        .clickable { marked = j }
                ) {
                    FileThumb(vm.pathOf(j), false, modifier = Modifier.fillMaxSize())
                    Text(
                        "${(s * 100).roundToInt()} %", color = Color.White, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelSmall,
                        modifier = Modifier.align(Alignment.BottomStart).padding(4.dp).clip(RoundedCornerShape(6.dp))
                            .background(Color(0xAA000000)).padding(horizontal = 6.dp, vertical = 1.dp)
                    )
                }
            }
            if (!all) item(span = { GridItemSpan(maxLineSpan) }) {
                TextButton(onClick = { all = true }) {
                    Icon(Icons.Filled.GridView, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp))
                    Text("Buscar entre todas las imágenes sin par")
                }
            }
        }
        Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { vm.markAlone(i) }, modifier = Modifier.weight(1f)) { Text("No tiene par") }
            Button(onClick = { marked?.let { vm.useManual(i, it) } }, enabled = marked != null, modifier = Modifier.weight(1f)) {
                Text("Usar la marcada", fontWeight = FontWeight.Bold)
            }
        }
    }
}
