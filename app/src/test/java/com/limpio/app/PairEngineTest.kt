package com.limpio.app

import java.util.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PairEngineTest {
    private val W = 96
    private val H = 128

    private fun rgb(r: Int, g: Int, b: Int) = (0xFF shl 24) or (r shl 16) or (g shl 8) or b
    private fun cl(v: Int) = if (v < 0) 0 else if (v > 255) 255 else v

    /** Escena sintetica determinista: degradado + rectangulos + circulos. */
    private fun scene(seed: Long): IntArray {
        val rnd = Random(seed)
        val px = IntArray(W * H)
        val c0 = IntArray(3) { rnd.nextInt(256) }
        val c1 = IntArray(3) { rnd.nextInt(256) }
        val ang = rnd.nextDouble() * Math.PI
        for (y in 0 until H) for (x in 0 until W) {
            val t = ((x * Math.cos(ang) + y * Math.sin(ang)) / 160.0 + 0.5).coerceIn(0.0, 1.0)
            px[y * W + x] = rgb(
                (c0[0] + (c1[0] - c0[0]) * t).toInt(),
                (c0[1] + (c1[1] - c0[1]) * t).toInt(),
                (c0[2] + (c1[2] - c0[2]) * t).toInt()
            )
        }
        repeat(10) {
            val x0 = rnd.nextInt(W - 10); val y0 = rnd.nextInt(H - 10)
            val x1 = minOf(W, x0 + 10 + rnd.nextInt(40)); val y1 = minOf(H, y0 + 10 + rnd.nextInt(50))
            val col = rgb(rnd.nextInt(256), rnd.nextInt(256), rnd.nextInt(256))
            for (y in y0 until y1) for (x in x0 until x1) px[y * W + x] = col
        }
        repeat(6) {
            val cx = rnd.nextInt(W); val cy = rnd.nextInt(H); val r = 6 + rnd.nextInt(20)
            val col = rgb(rnd.nextInt(256), rnd.nextInt(256), rnd.nextInt(256))
            for (y in maxOf(0, cy - r) until minOf(H, cy + r)) for (x in maxOf(0, cx - r) until minOf(W, cx + r)) {
                if ((x - cx) * (x - cx) + (y - cy) * (y - cy) <= r * r) px[y * W + x] = col
            }
        }
        return px
    }

    /** Reduccion por caja a (nw x nh). */
    private fun box(src: IntArray, w: Int, h: Int, nw: Int, nh: Int): IntArray {
        val out = IntArray(nw * nh)
        for (oy in 0 until nh) for (ox in 0 until nw) {
            val x0 = ox * w / nw; val x1 = maxOf(x0 + 1, (ox + 1) * w / nw)
            val y0 = oy * h / nh; val y1 = maxOf(y0 + 1, (oy + 1) * h / nh)
            var r = 0; var g = 0; var b = 0; var n = 0
            for (y in y0 until y1) for (x in x0 until x1) {
                val p = src[y * w + x]
                r += (p shr 16) and 255; g += (p shr 8) and 255; b += p and 255; n++
            }
            out[oy * nw + ox] = rgb(r / n, g / n, b / n)
        }
        return out
    }

    private fun colorEdit(src: IntArray): IntArray = IntArray(src.size) {
        val p = src[it]
        val r = (p shr 16) and 255; val g = (p shr 8) and 255; val b = p and 255
        val gr = (r + g + b) / 3
        // saturacion +30%, brillo/contraste, ligero desvio de color
        val r2 = cl(((gr + (r - gr) * 1.3) * 1.3 + 20).toInt() + 8)
        val g2 = cl(((gr + (g - gr) * 1.3) * 1.3 + 20).toInt())
        val b2 = cl(((gr + (b - gr) * 1.3) * 1.3 + 20).toInt() - 10)
        rgb(r2, g2, b2)
    }

    private fun paint(src: IntArray, seed: Long): IntArray {
        val out = src.copyOf()
        val rnd = Random(seed)
        // ~5% del area: 24x25 de 96x128 = 600 / 12288
        val x0 = rnd.nextInt(W - 24); val y0 = rnd.nextInt(H - 25)
        // Retoque: tono local desplazado +-70 por canal
        val d = IntArray(3) { (if (rnd.nextBoolean()) 70 else -70) }
        for (y in y0 until y0 + 25) for (x in x0 until x0 + 24) {
            val q = src[y * W + x]
            out[y * W + x] = rgb(cl(((q shr 16) and 255) + d[0]), cl(((q shr 8) and 255) + d[1]), cl((q and 255) + d[2]))
        }
        return out
    }

    /** Rotacion horaria 90 grados de una imagen w x h. */
    private fun rot90(src: IntArray, w: Int, h: Int): IntArray {
        val out = IntArray(w * h)
        for (y in 0 until h) for (x in 0 until w) out[x * h + (h - 1 - y)] = src[y * w + x]
        return out
    }

    private fun feat(px: IntArray, w: Int = W, h: Int = H, rot: Int = 0) = PairMath.featureFromPixels(px, w, h, rot)
    private fun sim(a: IntArray, b: IntArray) = PairMath.similarity(feat(a), feat(b))

    @Test fun resizedScoresHigh() {
        var min = 1f
        for (s in 1L..10L) {
            val a = scene(s)
            val small = box(a, W, H, 48, 64)
            val sc = PairMath.similarity(feat(a), feat(small, 48, 64))
            min = minOf(min, sc)
        }
        println("resize min=$min")
        assertTrue("min=$min", min >= 0.85f)
    }

    @Test fun colorEditScoresHigh() {
        var min = 1f
        for (s in 1L..10L) {
            val a = scene(s)
            min = minOf(min, sim(a, colorEdit(a)))
        }
        println("colorEdit min=$min")
        assertTrue("min=$min", min >= 0.75f)
    }

    @Test fun smallPaintScoresHigh() {
        var min = 1f
        for (s in 1L..10L) {
            val a = scene(s)
            min = minOf(min, sim(a, paint(a, s + 500)))
        }
        println("paint min=$min")
        assertTrue("min=$min", min >= 0.7f)
    }

    @Test fun differentScenesScoreLow() {
        val f = (1L..10L).map { feat(scene(it * 7919)) }
        var max = 0f
        for (i in f.indices) for (j in i + 1 until f.size) {
            val s = PairMath.similarity(f[i], f[j])
            assertEquals(s, PairMath.similarity(f[j], f[i]), 1e-6f)
            max = maxOf(max, s)
        }
        println("different max=$max")
        assertTrue("max=$max", max <= 0.35f)
    }

    @Test fun rotationMatchesPhysicalRotation() {
        var min = 1f
        for (s in 1L..5L) {
            val a = scene(s)
            val r = rot90(a, W, H) // H x W
            // 'r' es 'a' girada 90 horario; aplicar rotation=90 a 'a' debe dar lo mismo que 'r' con 0
            val sc = PairMath.similarity(feat(r, H, W, 0), feat(a, W, H, 90))
            min = minOf(min, sc)
        }
        println("rotation min=$min")
        assertTrue("min=$min", min >= 0.95f)
    }

    private fun buildSet(): Pair<List<PairFeature?>, Map<Int, Int>> {
        val items = ArrayList<Pair<PairFeature, Int>>() // feature, id de pareja
        for (s in 1L..8L) {
            val a = scene(s * 104729)
            val b = if (s % 2 == 0L) colorEdit(box(a, W, H, 48, 64)) else paint(a, s)
            val bw = if (s % 2 == 0L) 48 else W
            val bh = if (s % 2 == 0L) 64 else H
            items.add(feat(a) to s.toInt())
            items.add(feat(b, bw, bh) to s.toInt())
        }
        items.shuffle(Random(42))
        val feats = items.map { it.first }
        val partner = HashMap<Int, Int>()
        for (i in items.indices) for (j in items.indices) {
            if (i != j && items[i].second == items[j].second) partner[i] = j
        }
        return feats to partner
    }

    @Test fun neighborsAndMatchRecoverPairs() {
        val (feats, partner) = buildSet()
        val neigh = PairMath.neighbors(feats, 6)
        val ms = PairMath.match(neigh, 0.5f)
        println("match count=${ms.size} min=${ms.minOf { it.score }}")
        assertEquals(8, ms.size)
        val seen = HashSet<Int>()
        for (m in ms) {
            assertTrue(seen.add(m.a)); assertTrue(seen.add(m.b))
            assertEquals(m.b, partner[m.a])
        }
        // null -> lista vacia
        val withNull = PairMath.neighbors(listOf(null, feats[0], feats[1]), 6)
        assertTrue(withNull[0].isEmpty())
    }

    @Test fun matchRejectedThresholdAndDoubt() {
        val a = scene(11); val b = colorEdit(a)
        val c = IntArray(a.size) { val q = a[it]; rgb(cl(((q shr 16) and 255) + 12), cl(((q shr 8) and 255) + 12), cl((q and 255) + 12)) }
        val fa = feat(a); val fb = feat(b)
        val two = PairMath.neighbors(listOf(fa, fb), 6)
        val m = PairMath.match(two, 0.5f)
        println("pair score=${m.firstOrNull()?.score} doubtful=${m.firstOrNull()?.doubtful}")
        assertEquals(1, m.size)
        assertTrue(!m[0].doubtful)
        assertTrue(PairMath.match(two, 0.999f).isEmpty())
        assertTrue(PairMath.match(two, 0.5f, rejected = setOf(PairMath.pairKey(1, 0))).isEmpty())
        assertEquals(PairMath.pairKey(3, 9), PairMath.pairKey(9, 3))

        val d = IntArray(a.size) { val q = a[it]; rgb(cl(((q shr 16) and 255) + 24), cl(((q shr 8) and 255) + 24), cl((q and 255) + 24)) }
        val three = PairMath.neighbors(listOf(fa, feat(c), feat(d)), 6)
        val m3 = PairMath.match(three, 0.5f)
        assertEquals(1, m3.size)
        assertTrue(m3[0].doubtful)
    }

    @Test fun numbering() {
        assertEquals(13, PairMath.nextNumber(listOf("0003.jpg", "0012.png", "abc.jpg", "7x.jpg")))
        assertEquals(1, PairMath.nextNumber(emptyList()))
        assertEquals("0012.jpg", PairMath.numberName(12, "jpg"))
        assertEquals("12345.png", PairMath.numberName(12345, "png"))
        assertEquals("0005", PairMath.numberName(5, ""))
    }
}
