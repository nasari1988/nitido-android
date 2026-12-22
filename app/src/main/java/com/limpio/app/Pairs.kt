package com.limpio.app

import android.app.Application
import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

enum class PairsPhase { SETUP, SCANNING, REVIEW, DONE, VERIFY_LOADING, VERIFY }
enum class VerifyFilter(val label: String) { ALL("Todos"), LOW("Parecido bajo"), MISSING("Sin pareja") }

/** Junta Antes y Después por nombre sin extensión, en orden 0001, 0002… 10000. */
object PairsJoin {
    fun join(before: List<String>, after: List<String>): Triple<Map<String, String>, Map<String, String>, List<String>> {
        fun key(p: String) = p.substringAfterLast('/').substringBeforeLast('.')
        val bm = before.associateBy(::key)
        val am = after.associateBy(::key)
        return Triple(bm, am, (bm.keys + am.keys).sortedWith(compareBy({ it.length }, { it })))
    }
}

/** Un par ya guardado: mismo nombre (sin extensión) en Antes y en Después. */
data class VerifyRow(val key: String, val before: String?, val after: String?, val score: Float?) {
    val missing get() = before == null || after == null
    val low get() = !missing && (score ?: 0f) < PairsViewModel.LOW_SCORE
}
enum class PairsTab(val label: String) { REVIEW("Por revisar"), DOUBT("Dudosos"), ALONE("Sin par") }

/** Un par por revisar (índices en [PairsViewModel.images]). */
data class PairItem(val a: Int, val b: Int, val score: Float, val doubtful: Boolean, val manual: Boolean = false)

/** Lo que el usuario decidió y debe recordarse entre sesiones, por carpeta. */
object PairsMemory {
    private fun file(ctx: Context) = File(ctx.filesDir, "pares_estado.json")

    private fun all(ctx: Context): JSONObject = try {
        JSONObject(file(ctx).takeIf { it.exists() }?.readText() ?: "{}")
    } catch (e: Exception) { JSONObject() }

    fun load(ctx: Context, folder: String): Pair<Set<String>, Set<String>> {
        val o = all(ctx).optJSONObject(folder) ?: return emptySet<String>() to emptySet()
        fun set(k: String) = o.optJSONArray(k)?.let { a -> (0 until a.length()).map { a.getString(it) }.toSet() }.orEmpty()
        return set("noEsPar") to set("sinPar")
    }

    fun save(ctx: Context, folder: String, rejected: Set<String>, alone: Set<String>) {
        val root = all(ctx)
        root.put(folder, JSONObject().put("noEsPar", JSONArray(rejected.toList())).put("sinPar", JSONArray(alone.toList())))
        try {
            val tmp = File(file(ctx).absolutePath + ".tmp")
            tmp.writeText(root.toString())
            tmp.renameTo(file(ctx))
        } catch (_: Exception) {}
    }

    fun key(a: String, b: String) = if (a < b) "$a|$b" else "$b|$a"
}

class PairsViewModel(app: Application) : AndroidViewModel(app) {
    private val ctx get() = getApplication<Application>()
    private val prefs = app.getSharedPreferences("pares", Context.MODE_PRIVATE)

    // ---------- Configuración ----------
    var folder by mutableStateOf(prefs.getString("carpeta", null))
        private set
    var beforeDir by mutableStateOf(prefs.getString("antes", null))
        private set
    var afterDir by mutableStateOf(prefs.getString("despues", null))
        private set
    var threshold by mutableFloatStateOf(prefs.getFloat("umbral", 0.30f))
        private set
    var suggestOlder by mutableStateOf(prefs.getBoolean("sugerir", true))
        private set
    var imageCount by mutableStateOf(0)
        private set

    // ---------- Proceso ----------
    var phase by mutableStateOf(PairsPhase.SETUP)
        private set
    var progressText by mutableStateOf("")
        private set
    var progress by mutableFloatStateOf(0f)
        private set
    var error by mutableStateOf<String?>(null)

    // ---------- Resultado ----------
    var images by mutableStateOf<List<String>>(emptyList())
        private set
    private var features: List<PairFeature?> = emptyList()
    private var neigh: List<List<PairMath.Candidate>> = emptyList()
    /** Índices ya movidos a Antes/Después. */
    private var done by mutableStateOf<Set<Int>>(emptySet())
    private var rejected: Set<String> = emptySet()
    var alone by mutableStateOf<Set<String>>(emptySet())
        private set
    var pairs by mutableStateOf<List<PairItem>>(emptyList())
        private set
    /** Pares saltados en esta sesión (van al final). */
    private var skipped by mutableStateOf<List<Long>>(emptyList())
    var tab by mutableStateOf(PairsTab.REVIEW)
    /** Par elegido a mano desde "Sin par" (se revisa como cualquier otro). */
    var manual by mutableStateOf<PairItem?>(null)
        private set
    /** Qué lado es Antes en el par actual (0 = a, 1 = b). */
    var beforeSide by mutableStateOf(0)
    var confirmed by mutableStateOf(0)
        private set
    var lastName by mutableStateOf("")
        private set
    var nextNumber by mutableStateOf(1)
        private set
    /** Imagen sin par que se está revisando a mano (índice en images). */
    var aloneOpen by mutableStateOf<Int?>(null)

    private var job: Job? = null

    init { refreshSetup() }

    fun chooseFolder(path: String) {
        folder = path
        beforeDir = "$path/Antes"
        afterDir = "$path/Después"
        savePrefs()
        refreshSetup()
    }

    fun chooseBefore(path: String) { beforeDir = path; savePrefs(); refreshSetup() }
    fun chooseAfter(path: String) { afterDir = path; savePrefs(); refreshSetup() }
    fun changeThreshold(v: Float) { threshold = v.coerceIn(0.30f, 1f); savePrefs() }
    fun changeSuggest(v: Boolean) { suggestOlder = v; savePrefs() }

    private fun savePrefs() {
        prefs.edit().putString("carpeta", folder).putString("antes", beforeDir).putString("despues", afterDir)
            .putFloat("umbral", threshold).putBoolean("sugerir", suggestOlder).apply()
    }

    private fun listImages(dir: String): List<String> =
        File(dir).listFiles().orEmpty()
            .filter { it.isFile && !it.name.startsWith(".") && FileTypes.kindOf(it.name) == FileKind.IMAGE }
            .sortedBy { it.name.lowercase() }.map { it.absolutePath }

    fun refreshSetup() {
        val f = folder ?: return
        viewModelScope.launch {
            val (n, next) = withContext(Dispatchers.IO) {
                listImages(f).size to nextFree()
            }
            imageCount = n
            nextNumber = next
        }
    }

    private fun nextFree(): Int {
        val names = listOfNotNull(beforeDir, afterDir).flatMap { File(it).list()?.toList().orEmpty() }
        return PairMath.nextNumber(names)
    }

    fun beforeCount(): Int = beforeDir?.let { File(it).list()?.size } ?: 0

    /** Antes, Después y la carpeta de imágenes deben ser distintas (Android no distingue mayúsculas). */
    private fun foldersOk(): Boolean {
        val dirs = listOfNotNull(folder, beforeDir, afterDir).map { File(it).canonicalPath.lowercase() }
        val ok = dirs.distinct().size == dirs.size
        error = if (ok) null else "Elige tres carpetas distintas: la de imágenes, Antes y Después."
        return ok
    }

    // ---------- Buscar ----------
    fun start() {
        val f = folder ?: return
        if (!foldersOk()) return
        job?.cancel()
        phase = PairsPhase.SCANNING
        error = null
        progress = 0f
        job = viewModelScope.launch {
            try {
                val list = withContext(Dispatchers.IO) { listImages(f) }
                images = list
                val (rej, al) = withContext(Dispatchers.IO) { PairsMemory.load(ctx, f) }
                rejected = rej
                alone = al
                progressText = "Leyendo imágenes…"
                features = withContext(Dispatchers.IO) {
                    PairFeatures.load(ctx, list) { d, t ->
                        viewModelScope.launch(Dispatchers.Main) {
                            progress = d.toFloat() / t.coerceAtLeast(1) * 0.6f
                            progressText = "Leyendo imágenes: $d de $t"
                        }
                    }
                }
                progressText = "Comparando ${list.size} imágenes…"
                neigh = withContext(Dispatchers.Default) {
                    PairMath.neighbors(features, k = 6) { i ->
                        if (i % 50 == 0) viewModelScope.launch(Dispatchers.Main) {
                            progress = 0.6f + 0.4f * i / list.size.coerceAtLeast(1)
                        }
                    }
                }
                done = emptySet()
                skipped = emptyList()
                confirmed = 0
                nextNumber = withContext(Dispatchers.IO) { nextFree() }
                rebuild()
                tab = PairsTab.REVIEW
                phase = PairsPhase.REVIEW
                prepareSide()
            } catch (e: Exception) {
                error = e.message ?: "No se pudo leer la carpeta"
                phase = PairsPhase.SETUP
            }
        }
    }

    fun cancel() { job?.cancel(); phase = PairsPhase.SETUP }

    /** Vuelve a emparejar con lo que queda (sin lo movido ni lo rechazado). */
    private fun rebuild() {
        val rejIdx = HashSet<Long>()
        val index = images.withIndex().associate { (i, p) -> p to i }
        rejected.forEach { k ->
            val a = index[k.substringBefore('|')]; val b = index[k.substringAfter('|')]
            if (a != null && b != null) rejIdx += PairMath.pairKey(a, b)
        }
        val alive = neigh.mapIndexed { i, l ->
            if (i in done || images[i] in alone) emptyList() else l.filter { it.other !in done && images[it.other] !in alone }
        }
        pairs = PairMath.match(alive, threshold, rejected = rejIdx).map { PairItem(it.a, it.b, it.score, it.doubtful) }
    }

    private fun queueFor(t: PairsTab): List<PairItem> {
        val list = pairs.filter { it.a !in done && it.b !in done && (if (t == PairsTab.DOUBT) it.doubtful else !it.doubtful) }
        val sk = skipped
        return list.sortedBy { p -> sk.indexOf(PairMath.pairKey(p.a, p.b)).let { if (it < 0) -1 else it } }
    }

    fun reviewCount() = queueFor(PairsTab.REVIEW).size
    fun doubtCount() = queueFor(PairsTab.DOUBT).size
    fun safeCount() = pairs.count { it.a !in done && it.b !in done && !it.doubtful && it.score >= 0.95f }

    /** Imágenes sin par: no están en ningún par pendiente ni movidas. */
    fun aloneList(): List<Int> {
        val inPairs = pairs.filter { it.a !in done && it.b !in done }.flatMap { listOf(it.a, it.b) }.toSet()
        return images.indices.filter { it !in done && it !in inPairs && images[it] !in alone }
    }

    fun current(): PairItem? = manual ?: when (tab) {
        PairsTab.ALONE -> null
        else -> queueFor(tab).firstOrNull()
    }

    /** La sugerencia: la más vieja es Antes. */
    fun prepareSide() {
        val p = current() ?: return
        beforeSide = if (!suggestOlder) 0 else {
            val ma = File(images[p.a]).lastModified(); val mb = File(images[p.b]).lastModified()
            if (mb < ma) 1 else 0
        }
    }

    fun pathOf(i: Int) = images[i]

    // ---------- Decisiones ----------
    fun confirm() {
        val p = current() ?: return
        val (bi, ai) = if (beforeSide == 0) p.a to p.b else p.b to p.a
        viewModelScope.launch {
            val ok = withContext(Dispatchers.IO) { movePair(images[bi], images[ai]) }
            if (ok) {
                done = done + p.a + p.b
                confirmed++
                // Un par hecho a mano puede dejar suelta a la que era pareja de alguna: se reacomoda.
                if (manual != null) { manual = null; rebuild() }
            } else error = "No se pudieron mover las imágenes"
            prepareSide()
        }
    }

    /** Confirma de golpe los pares seguros (95 % o más) usando la sugerencia. */
    var busy by mutableStateOf(false)
        private set

    fun confirmSafe() {
        val list = pairs.filter { it.a !in done && it.b !in done && !it.doubtful && it.score >= 0.95f }
        busy = true
        viewModelScope.launch {
            var n = 0
            for (p in list) {
                val older = File(images[p.b]).lastModified() < File(images[p.a]).lastModified()
                val (bi, ai) = if (suggestOlder && older) p.b to p.a else p.a to p.b
                val ok = withContext(Dispatchers.IO) { movePair(images[bi], images[ai]) }
                if (ok) { done = done + p.a + p.b; confirmed++; n++ }
                progressText = "Moviendo $n de ${list.size}…"
            }
            busy = false
            prepareSide()
        }
    }

    private fun movePair(before: String, after: String): Boolean {
        val bd = File(beforeDir ?: return false).apply { mkdirs() }
        val ad = File(afterDir ?: return false).apply { mkdirs() }
        // Número libre en las dos carpetas.
        var n = nextNumber
        val be = File(before).extension; val ae = File(after).extension
        while (File(bd, PairMath.numberName(n, be)).exists() || File(ad, PairMath.numberName(n, ae)).exists()) n++
        val bt = File(bd, PairMath.numberName(n, be)); val at = File(ad, PairMath.numberName(n, ae))
        if (!FileMove.move(File(before), bt)) return false
        if (!FileMove.move(File(after), at)) { FileMove.move(bt, File(before)); return false }
        lastName = PairMath.numberName(n, be)
        nextNumber = n + 1
        return true
    }

    fun notPair() {
        val p = current() ?: return
        rejected = rejected + PairsMemory.key(images[p.a], images[p.b])
        manual = null
        PairsMemory.save(ctx, folder ?: return, rejected, alone)
        rebuild()
        prepareSide()
    }

    fun skip() {
        val p = current() ?: return
        if (manual != null) { manual = null; prepareSide(); return }
        val k = PairMath.pairKey(p.a, p.b)
        skipped = skipped.filter { it != k } + k
        prepareSide()
    }

    fun swapSide(side: Int) { beforeSide = side }

    // ---------- Sin par ----------
    /** Las más parecidas a [i] entre las que siguen sueltas. */
    fun candidatesFor(i: Int, all: Boolean): List<Pair<Int, Float>> {
        val fi = features.getOrNull(i) ?: return emptyList()
        return if (!all) {
            neigh.getOrNull(i).orEmpty().filter { it.other !in done }.map { it.other to it.score }
        } else {
            val loose = aloneList().toSet() + pairs.filter { it.a !in done && it.b !in done }.flatMap { listOf(it.a, it.b) }
            loose.filter { it != i }.mapNotNull { j -> features.getOrNull(j)?.let { j to PairMath.similarity(fi, it) } }
                .sortedByDescending { it.second }
        }
    }

    fun useManual(i: Int, j: Int) {
        manual = PairItem(i, j, features.getOrNull(i)?.let { a -> features.getOrNull(j)?.let { PairMath.similarity(a, it) } } ?: 0f,
            doubtful = true, manual = true)
        aloneOpen = null
        prepareSide()
    }

    fun markAlone(i: Int) {
        alone = alone + images[i]
        aloneOpen = null
        PairsMemory.save(ctx, folder ?: return, rejected, alone)
    }

    fun restartSetup() { phase = PairsPhase.SETUP; manual = null; refreshSetup() }

    // ---------------------------------------------------------------- Verificar pares hechos
    companion object { const val LOW_SCORE = 0.60f }

    var verifyRows by mutableStateOf<List<VerifyRow>>(emptyList())
        private set
    var verifyFilter by mutableStateOf(VerifyFilter.ALL)
    var verifySelection by mutableStateOf<Set<String>>(emptySet())
    /** Par abierto lado a lado (clave), o null para la lista. */
    var verifyOpen by mutableStateOf<String?>(null)

    fun shownRows(): List<VerifyRow> = when (verifyFilter) {
        VerifyFilter.ALL -> verifyRows
        VerifyFilter.LOW -> verifyRows.filter { it.low }
        VerifyFilter.MISSING -> verifyRows.filter { it.missing }
    }

    fun startVerify() {
        val bd = beforeDir ?: return
        val ad = afterDir ?: return
        if (!foldersOk()) return
        job?.cancel()
        phase = PairsPhase.VERIFY_LOADING
        progress = 0f
        progressText = "Leyendo Antes y Después…"
        job = viewModelScope.launch {
            val b = withContext(Dispatchers.IO) { listImages(bd) }
            val a = withContext(Dispatchers.IO) { listImages(ad) }
            val (bm, am, keys) = PairsJoin.join(b, a)
            val both = keys.filter { it in bm && it in am }
            val paths = both.flatMap { listOf(bm.getValue(it), am.getValue(it)) }
            val feats = withContext(Dispatchers.IO) {
                PairFeatures.load(ctx, paths) { d, t ->
                    viewModelScope.launch(Dispatchers.Main) {
                        progress = d.toFloat() / t.coerceAtLeast(1)
                        progressText = "Revisando imágenes: $d de $t"
                    }
                }
            }
            val score = HashMap<String, Float>()
            both.forEachIndexed { i, k ->
                val fa = feats[2 * i]; val fb = feats[2 * i + 1]
                if (fa != null && fb != null) score[k] = PairMath.similarity(fa, fb)
            }
            verifyRows = keys.map { VerifyRow(it, bm[it], am[it], score[it]) }
            verifySelection = emptySet()
            verifyOpen = null
            phase = PairsPhase.VERIFY
        }
    }

    fun verifyBack() {
        when {
            verifyOpen != null -> verifyOpen = null
            verifySelection.isNotEmpty() -> verifySelection = emptySet()
            else -> restartSetup()
        }
    }

    private fun replaceRow(key: String, row: VerifyRow?) {
        verifyRows = if (row == null) verifyRows.filterNot { it.key == key } else verifyRows.map { if (it.key == key) row else it }
    }

    /** Antes ⇄ Después (cada archivo conserva su extensión). */
    fun swapPair(key: String) {
        val r = verifyRows.firstOrNull { it.key == key } ?: return
        val b = r.before ?: return; val a = r.after ?: return
        viewModelScope.launch {
            val ok = withContext(Dispatchers.IO) {
                val bd = File(b).parentFile!!; val ad = File(a).parentFile!!
                val tmpB = File(bd, ".cambio_" + File(b).name)
                val newB = File(bd, key + "." + File(a).extension)
                val newA = File(ad, key + "." + File(b).extension)
                when {
                    !FileMove.move(File(b), tmpB) -> false
                    !FileMove.move(File(a), newB) -> { FileMove.move(tmpB, File(b)); false }
                    !FileMove.move(tmpB, newA) -> { FileMove.move(newB, File(a)); FileMove.move(tmpB, File(b)); false }
                    else -> true
                }
            }
            if (ok) {
                val bd = File(b).parentFile!!; val ad = File(a).parentFile!!
                replaceRow(key, r.copy(before = File(bd, key + "." + File(a).extension).absolutePath, after = File(ad, key + "." + File(b).extension).absolutePath))
            } else error = "No se pudo intercambiar"
        }
    }

    /** Regresa las dos a la carpeta de imágenes para emparejarlas de nuevo. */
    fun undoPair(key: String) {
        val r = verifyRows.firstOrNull { it.key == key } ?: return
        val src = folder ?: return
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                listOfNotNull(r.before?.let { it to "antes" }, r.after?.let { it to "despues" }).forEach { (p, tag) ->
                    var t = File(src, "par${key}_$tag.${File(p).extension}")
                    var n = 2
                    while (t.exists()) t = File(src, "par${key}_${tag}_${n++}.${File(p).extension}")
                    FileMove.move(File(p), t)
                }
            }
            replaceRow(key, null)
            if (verifyOpen == key) verifyOpen = null
        }
    }

    /** Borra para siempre las imágenes de los pares indicados. */
    fun deletePairs(keys: Collection<String>) {
        val rows = verifyRows.filter { it.key in keys }
        viewModelScope.launch {
            withContext(Dispatchers.IO) { rows.forEach { r -> listOfNotNull(r.before, r.after).forEach { File(it).delete() } } }
            val gone = rows.map { it.key }.toSet()
            verifyRows = verifyRows.filterNot { it.key in gone }
            verifySelection = verifySelection - gone
            if (verifyOpen in gone) verifyOpen = null
        }
    }
}
