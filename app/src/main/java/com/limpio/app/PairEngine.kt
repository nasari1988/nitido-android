package com.limpio.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.exifinterface.media.ExifInterface
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

/** Huella de una imagen: gray = 16x16 normalizado (media 0, norma 1), hash = pHash DCT 64 bits. */
class PairFeature(val gray: FloatArray, val hash: Long, val aspect: Float)

object PairMath {
    const val GRAY = 16
    private const val DCT_N = 32
    private const val DCT_K = 8

    // Tabla del DCT-II: cos(pi*(2x+1)*u / 2N)
    private val dctCos: Array<DoubleArray> = Array(DCT_K) { u ->
        DoubleArray(DCT_N) { x -> Math.cos(Math.PI * (2 * x + 1) * u / (2.0 * DCT_N)) }
    }

    /** Promedio por area de una luminancia w x h a n x n. */
    private fun areaAvg(src: FloatArray, w: Int, h: Int, n: Int): FloatArray {
        val out = FloatArray(n * n)
        for (oy in 0 until n) {
            val y0 = (oy.toLong() * h / n).toInt()
            val y1 = maxOf(y0 + 1, ((oy + 1).toLong() * h + n - 1).div(n).toInt()).coerceAtMost(h)
            for (ox in 0 until n) {
                val x0 = (ox.toLong() * w / n).toInt()
                val x1 = maxOf(x0 + 1, ((ox + 1).toLong() * w + n - 1).div(n).toInt()).coerceAtMost(w)
                var s = 0f
                for (y in y0 until y1) {
                    val row = y * w
                    for (x in x0 until x1) s += src[row + x]
                }
                out[oy * n + ox] = s / ((y1 - y0) * (x1 - x0))
            }
        }
        return out
    }

    fun featureFromPixels(argb: IntArray, w: Int, h: Int, rotation: Int = 0): PairFeature {
        val rot = ((rotation % 360) + 360) % 360
        val rw = if (rot == 90 || rot == 270) h else w
        val rh = if (rot == 90 || rot == 270) w else h
        val lum = FloatArray(rw * rh)
        for (yy in 0 until rh) {
            for (xx in 0 until rw) {
                // Indice de origen segun la rotacion (en sentido horario)
                val sx: Int
                val sy: Int
                when (rot) {
                    90 -> { sx = yy; sy = h - 1 - xx }
                    180 -> { sx = w - 1 - xx; sy = h - 1 - yy }
                    270 -> { sx = w - 1 - yy; sy = xx }
                    else -> { sx = xx; sy = yy }
                }
                val p = argb[sy * w + sx]
                val r = (p shr 16) and 0xFF
                val g = (p shr 8) and 0xFF
                val b = p and 0xFF
                lum[yy * rw + xx] = 0.299f * r + 0.587f * g + 0.114f * b
            }
        }
        // gray 16x16 normalizado
        val gray = areaAvg(lum, rw, rh, GRAY)
        var mean = 0.0
        for (v in gray) mean += v
        mean /= gray.size
        var norm = 0.0
        for (i in gray.indices) {
            val d = (gray[i] - mean).toFloat()
            gray[i] = d
            norm += d.toDouble() * d
        }
        norm = Math.sqrt(norm)
        if (norm < 1e-3) java.util.Arrays.fill(gray, 0f)
        else for (i in gray.indices) gray[i] = (gray[i] / norm).toFloat()

        // pHash: DCT 32x32, bloque 8x8 sin DC, umbral = mediana
        val s32 = areaAvg(lum, rw, rh, DCT_N)
        val tmp = DoubleArray(DCT_K * DCT_N) // [u][y]: DCT sobre x
        for (y in 0 until DCT_N) {
            for (u in 0 until DCT_K) {
                var s = 0.0
                val c = dctCos[u]
                for (x in 0 until DCT_N) s += s32[y * DCT_N + x] * c[x]
                tmp[u * DCT_N + y] = s
            }
        }
        val coef = DoubleArray(DCT_K * DCT_K)
        for (v in 0 until DCT_K) {
            val c = dctCos[v]
            for (u in 0 until DCT_K) {
                var s = 0.0
                for (y in 0 until DCT_N) s += tmp[u * DCT_N + y] * c[y]
                coef[v * DCT_K + u] = s
            }
        }
        val sorted = DoubleArray(coef.size - 1) { coef[it + 1] }
        sorted.sort()
        val median = sorted[sorted.size / 2]
        var hash = 0L
        for (i in 1 until coef.size) {
            if (coef[i] > median) hash = hash or (1L shl i)
        }
        return PairFeature(gray, hash, rw.toFloat() / rh.toFloat())
    }

    private fun score(ncc: Float, hamming: Int, asA: Float, asB: Float): Float {
        val nccScore = if (ncc > 0f) ncc else 0f
        val hashScore = maxOf(0f, 1f - 2f * hamming / 64f)
        var s = 0.65f * nccScore + 0.35f * hashScore
        val hi = maxOf(asA, asB)
        val lo = minOf(asA, asB)
        if (lo <= 0f || hi / lo > 1.08f) s *= 0.6f
        return if (s < 0f) 0f else if (s > 1f) 1f else s
    }

    /** 0..1, simetrica. */
    fun similarity(a: PairFeature, b: PairFeature): Float {
        var dot = 0f
        val ga = a.gray
        val gb = b.gray
        for (i in ga.indices) dot += ga[i] * gb[i]
        return score(dot, java.lang.Long.bitCount(a.hash xor b.hash), a.aspect, b.aspect)
    }

    data class Candidate(val other: Int, val score: Float)

    /** Para cada huella (null = sin leer, lista vacia) sus k mejores vecinos por puntuacion. */
    fun neighbors(
        features: List<PairFeature?>,
        k: Int = 6,
        progress: (Int) -> Unit = {}
    ): List<List<Candidate>> {
        val total = features.size
        val kk = k.coerceAtLeast(1)
        val ids = ArrayList<Int>(total)
        for (i in 0 until total) if (features[i] != null) ids.add(i)
        val m = ids.size
        val flat = FloatArray(m * GRAY * GRAY)
        val hashes = LongArray(m)
        val aspects = FloatArray(m)
        for (p in 0 until m) {
            val f = features[ids[p]]!!
            System.arraycopy(f.gray, 0, flat, p * GRAY * GRAY, GRAY * GRAY)
            hashes[p] = f.hash
            aspects[p] = f.aspect
        }
        val topS = FloatArray(m * kk) { -1f }
        val topI = IntArray(m * kk) { -1 }

        fun insert(row: Int, other: Int, s: Float) {
            val base = row * kk
            val last = base + kk - 1
            if (s <= topS[last]) return
            var pos = last
            while (pos > base && topS[pos - 1] < s) {
                topS[pos] = topS[pos - 1]
                topI[pos] = topI[pos - 1]
                pos--
            }
            topS[pos] = s
            topI[pos] = other
        }

        val d = GRAY * GRAY
        for (i in 0 until m) {
            val oi = i * d
            val hi = hashes[i]
            val ai = aspects[i]
            for (j in i + 1 until m) {
                val oj = j * d
                var dot = 0f
                for (t in 0 until d) dot += flat[oi + t] * flat[oj + t]
                val s = score(dot, java.lang.Long.bitCount(hi xor hashes[j]), ai, aspects[j])
                insert(i, j, s)
                insert(j, i, s)
            }
            if ((i and 15) == 0) progress(ids[i])
        }
        progress(total)

        val result = ArrayList<List<Candidate>>(total)
        for (i in 0 until total) result.add(emptyList())
        val out = result as MutableList<List<Candidate>>
        for (p in 0 until m) {
            val list = ArrayList<Candidate>(kk)
            for (q in 0 until kk) {
                val idx = topI[p * kk + q]
                if (idx < 0) break
                list.add(Candidate(ids[idx], topS[p * kk + q]))
            }
            out[ids[p]] = list
        }
        return out
    }

    data class Match(val a: Int, val b: Int, val score: Float, val doubtful: Boolean)

    fun pairKey(a: Int, b: Int): Long {
        val lo = minOf(a, b).toLong()
        val hi = maxOf(a, b).toLong()
        return (lo shl 32) or hi
    }

    /** Emparejado unico y voraz; cada indice aparece como mucho una vez. */
    fun match(
        neigh: List<List<Candidate>>,
        threshold: Float,
        doubtBelow: Float = 0.70f,
        rejected: Set<Long> = emptySet()
    ): List<Match> {
        // Aristas validas deduplicadas (se queda la mejor puntuacion)
        val edges = HashMap<Long, Float>()
        for (i in neigh.indices) {
            for (c in neigh[i]) {
                if (c.other == i || c.other !in neigh.indices) continue
                if (c.score < threshold) continue
                val key = pairKey(i, c.other)
                if (key in rejected) continue
                val old = edges[key]
                if (old == null || c.score > old) edges[key] = c.score
            }
        }
        val sorted = edges.entries.sortedByDescending { it.value }
        val used = BooleanArray(neigh.size)
        val out = ArrayList<Match>()
        for (e in sorted) {
            val a = (e.key shr 32).toInt()
            val b = (e.key and 0xFFFFFFFFL).toInt()
            if (used[a] || used[b]) continue
            used[a] = true
            used[b] = true
            val sc = e.value
            var doubtful = sc < doubtBelow
            if (!doubtful) {
                for ((x, partner) in arrayOf(a to b, b to a)) {
                    for (c in neigh[x]) {
                        if (c.other == partner || c.other == x) continue
                        if (c.score < threshold || pairKey(x, c.other) in rejected) continue
                        if (c.score >= sc - 0.03f) { doubtful = true; break }
                    }
                    if (doubtful) break
                }
            }
            out.add(Match(a, b, sc, doubtful))
        }
        out.sortByDescending { it.score }
        return out
    }

    /** Siguiente numero libre: maximo de los digitos iniciales + 1 (minimo 1). */
    fun nextNumber(existingNames: Collection<String>): Int {
        var max = 0L
        for (n in existingNames) {
            var e = 0
            while (e < n.length && n[e] in '0'..'9') e++
            if (e == 0) continue
            val v = n.substring(0, e).toLongOrNull() ?: continue
            if (v > max) max = v
        }
        return (max + 1).coerceIn(1L, Int.MAX_VALUE.toLong()).toInt()
    }

    fun numberName(n: Int, ext: String): String {
        val digits = n.toString()
        val num = digits.padStart(4, '0')
        return if (ext.isEmpty()) num else "$num.$ext"
    }
}

object PairFeatures {
    private const val CACHE_NAME = "pares_huellas_v1.bin"
    private const val CACHE_MAGIC = 0x50414952 // "PAIR"

    private class Entry(val hash: Long, val aspect: Float, val gray: FloatArray)

    private fun keyOf(path: String): String {
        val f = File(path)
        return path + "|" + f.length() + "|" + f.lastModified()
    }

    private fun readCache(file: File): HashMap<String, Entry> {
        val map = HashMap<String, Entry>()
        try {
            if (!file.exists()) return map
            DataInputStream(BufferedInputStream(FileInputStream(file))).use { inp ->
                if (inp.readInt() != CACHE_MAGIC) return map
                val count = inp.readInt()
                for (i in 0 until count) {
                    val key = inp.readUTF()
                    val hash = inp.readLong()
                    val aspect = inp.readFloat()
                    val gray = FloatArray(PairMath.GRAY * PairMath.GRAY)
                    for (t in gray.indices) gray[t] = inp.readFloat()
                    map[key] = Entry(hash, aspect, gray)
                }
            }
        } catch (_: Throwable) {
            // Cache corrupta o truncada: se ignora lo leido a medias
        }
        return map
    }

    private fun writeCache(file: File, map: Map<String, Entry>) {
        try {
            val tmp = File(file.parentFile, file.name + ".tmp")
            DataOutputStream(BufferedOutputStream(FileOutputStream(tmp))).use { out ->
                out.writeInt(CACHE_MAGIC)
                out.writeInt(map.size)
                for ((key, e) in map) {
                    out.writeUTF(key)
                    out.writeLong(e.hash)
                    out.writeFloat(e.aspect)
                    for (v in e.gray) out.writeFloat(v)
                }
            }
            if (!tmp.renameTo(file)) {
                file.delete()
                tmp.renameTo(file)
            }
        } catch (_: Throwable) {
        }
    }

    private fun compute(path: String): PairFeature? {
        var bmp: Bitmap? = null
        try {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeFile(path, bounds)
            val bw = bounds.outWidth
            val bh = bounds.outHeight
            if (bw <= 0 || bh <= 0) return null
            val short = minOf(bw, bh)
            var sample = 1
            while (short / (sample * 2) >= 96) sample *= 2
            val opts = BitmapFactory.Options().apply {
                inSampleSize = sample
                inPreferredConfig = Bitmap.Config.ARGB_8888
            }
            bmp = BitmapFactory.decodeFile(path, opts) ?: return null
            val w = bmp.width
            val h = bmp.height
            val px = IntArray(w * h)
            bmp.getPixels(px, 0, w, 0, 0, w, h)
            val rotation = try {
                ExifInterface(path).rotationDegrees
            } catch (_: Throwable) {
                0
            }
            return PairMath.featureFromPixels(px, w, h, rotation)
        } catch (_: Throwable) {
            return null
        } finally {
            try { bmp?.recycle() } catch (_: Throwable) {}
        }
    }

    fun load(
        ctx: Context,
        paths: List<String>,
        onProgress: (done: Int, total: Int) -> Unit
    ): List<PairFeature?> {
        val total = paths.size
        val result = arrayOfNulls<PairFeature>(total)
        val cacheFile = File(ctx.filesDir, CACHE_NAME)
        val cache = readCache(cacheFile)
        val fresh = HashMap<String, Entry>()
        val done = AtomicInteger(0)
        val pool = Executors.newFixedThreadPool(4)
        try {
            val futures = paths.mapIndexed { idx, path ->
                pool.submit(Callable {
                    try {
                        val key = keyOf(path)
                        val hit = synchronized(cache) { cache[key] }
                        if (hit != null) {
                            result[idx] = PairFeature(hit.gray, hit.hash, hit.aspect)
                        } else {
                            val f = compute(path)
                            if (f != null) {
                                result[idx] = f
                                synchronized(fresh) { fresh[key] = Entry(f.hash, f.aspect, f.gray) }
                            }
                        }
                    } catch (_: Throwable) {
                    }
                    onProgress(done.incrementAndGet(), total)
                })
            }
            for (f in futures) {
                try { f.get() } catch (_: Throwable) {}
            }
        } finally {
            pool.shutdown()
        }
        if (fresh.isNotEmpty()) {
            val merged = HashMap(cache)
            merged.putAll(fresh)
            // Quitar huellas de imágenes que ya no están ahí (movidas o borradas).
            merged.keys.retainAll { File(it.substringBeforeLast('|').substringBeforeLast('|')).exists() }
            writeCache(cacheFile, merged)
        }
        return result.asList()
    }
}
