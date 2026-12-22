package com.limpio.app

import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.file.Files
import java.util.zip.CRC32

/**
 * Convierte un MP4 fragmentado (fMP4) en un MP4 normal copiando TODAS las muestras bit a bit.
 * Regla principal: o se convierte todo, o se lanza un error. Nunca un archivo parcial.
 */
object FragMp4 {
    data class Info(
        val fragmented: Boolean,
        val tracks: Int,
        val samples: Long,
        val durationMs: Long,
        val dataBytes: Long,
        /** Cuadros de la primera pista de video, contados en el índice (0 = no hay video). */
        val videoSamples: Long = 0
    )

    fun probe(file: File): Info = guard { RandomAccessFile(file, "r").use { parse(it).info() } }

    fun defragment(
        src: File,
        dst: File,
        progress: (Float) -> Unit = {},
        cancelled: () -> Boolean = { false }
    ): Info {
        // Antes de cualquier borrado: el destino jamás puede ser el original.
        if (src.canonicalFile == dst.canonicalFile || (dst.exists() && Files.isSameFile(src.toPath(), dst.toPath())))
            throw IOException("El destino no puede ser el mismo archivo original.")
        var done = false
        try {
            val result = guard {
                RandomAccessFile(src, "r").use { input ->
                    val length = input.length()
                    val movie = parse(input)
                    val expected = movie.info()
                    val crc = write(input, movie, dst, progress, cancelled)
                    if (input.length() != length) bad("el original cambió durante la copia")
                    verify(dst, expected, crc, progress, cancelled)
                }
            }
            done = true
            progress(1f)
            return result
        } finally {
            if (!done) dst.delete()
        }
    }

    // ---------------------------------------------------------------- utilidades

    private const val BUF = 1 shl 20
    private const val U32 = 0xFFFFFFFFL
    private const val MAX_SAMPLES = 20_000_000
    private const val SLACK = 16L // relleno tolerado sin índice dentro de un mdat

    private fun bad(why: String): Nothing = throw IOException("El archivo está incompleto o dañado: $why")

    private inline fun <T> guard(block: () -> T): T = try {
        block()
    } catch (e: IndexOutOfBoundsException) {
        bad("una tabla está cortada")
    } catch (e: java.nio.BufferUnderflowException) {
        bad("una tabla está cortada")
    } catch (e: IllegalArgumentException) {
        bad("contiene valores inválidos")
    } catch (e: NegativeArraySizeException) {
        bad("contiene tamaños inválidos")
    } catch (e: OutOfMemoryError) {
        throw IOException("No hay memoria suficiente para leer el índice del video.")
    }

    private class Ints {
        var a = IntArray(16)
        var n = 0
        fun add(v: Int) {
            if (n == a.size) a = a.copyOf(n * 2)
            a[n++] = v
        }
        operator fun get(i: Int) = a[i]
    }

    /** Caja dentro de un arreglo en memoria: [start, end) con cabecera de hdr bytes. */
    private class Box(val type: String, val buf: ByteArray, val start: Int, val hdr: Int, val end: Int) {
        val body get() = start + hdr
        fun data(): ByteBuffer = ByteBuffer.wrap(buf, body, end - body).slice()
        fun raw(): ByteArray = buf.copyOfRange(start, end)
        fun children(): List<Box> = boxes(buf, body, end)
        fun child(t: String) = children().firstOrNull { it.type == t }
        fun need(t: String) = child(t) ?: bad("falta la caja '$t'")
    }

    private fun boxes(buf: ByteArray, from: Int, to: Int): List<Box> {
        val out = ArrayList<Box>()
        var p = from
        while (to - p >= 8) {
            val bb = ByteBuffer.wrap(buf, p, to - p)
            var size = bb.int.toLong() and U32
            val type = String(buf, p + 4, 4, Charsets.ISO_8859_1)
            var hdr = 8
            if (size == 1L) {
                bb.position(p + 8)
                size = bb.long
                hdr = 16
            } else if (size == 0L) {
                size = (to - p).toLong()
            }
            if (size < hdr || size > to - p) bad("caja '$type' con tamaño inválido")
            out.add(Box(type, buf, p, hdr, p + size.toInt()))
            p += size.toInt()
        }
        return out
    }

    private class Top(val type: String, val start: Long, val hdr: Int, val size: Long) {
        val end get() = start + size
    }

    private fun scan(f: RandomAccessFile): List<Top> {
        val len = f.length()
        val out = ArrayList<Top>()
        var p = 0L
        val h = ByteArray(16)
        while (p < len) {
            if (len - p < 8) bad("sobran bytes al final (archivo cortado)")
            f.seek(p)
            f.readFully(h, 0, 8)
            var size = ByteBuffer.wrap(h).int.toLong() and U32
            val type = String(h, 4, 4, Charsets.ISO_8859_1)
            var hdr = 8
            if (h.sliceArray(4..7).any { it.toInt() and 0xFF !in 0x20..0x7E }) bad("hay datos sin estructura en el byte $p")
            if (size == 1L) {
                if (len - p < 16) bad("cabecera cortada")
                f.readFully(h, 8, 8)
                size = ByteBuffer.wrap(h, 8, 8).long
                hdr = 16
            } else if (size == 0L) {
                size = len - p
            }
            if (size < hdr) bad("caja '$type' con tamaño inválido")
            if (size > len - p) bad("la caja '$type' está cortada (faltan ${size - (len - p)} bytes)")
            out.add(Top(type, p, hdr, size))
            p += size
        }
        return out
    }

    private fun load(f: RandomAccessFile, t: Top, max: Long): Box {
        if (t.size > max) bad("la caja '${t.type}' es demasiado grande")
        val b = ByteArray(t.size.toInt())
        f.seek(t.start)
        f.readFully(b)
        return Box(t.type, b, 0, t.hdr, b.size)
    }

    // ---------------------------------------------------------------- modelo

    private class Chunk(val offset: Long, val bytes: Long, val count: Int)

    private class Track(val id: Int, val trak: Box, val timescale: Long) {
        val sizes = Ints()
        val durs = Ints() // uint32 guardado en Int
        val ctos = Ints()
        val sync = Ints() // 1 = muestra clave
        val chunks = ArrayList<Chunk>()
        var start = 0L // primer tiempo de decodificación (tfdt)
        var next = 0L // tiempo de decodificación siguiente
        var total = 0L // suma de duraciones
        var trex: IntArray? = null // descripción, duración, tamaño, flags
        val isVideo = trak.child("mdia")?.child("hdlr")?.raw()
            ?.let { it.size >= 20 && String(it, 16, 4, Charsets.ISO_8859_1) == "vide" } == true

        fun sample(size: Int, dur: Long, cto: Int, key: Boolean) {
            if (sizes.n >= MAX_SAMPLES) bad("demasiadas muestras")
            if (size < 0) bad("muestra demasiado grande")
            sizes.add(size)
            durs.add(dur.toInt())
            ctos.add(cto)
            sync.add(if (key) 1 else 0)
            next += dur
            total += dur
        }

        /** Ajusta la línea de tiempo al tfdt: el hueco se suma a la muestra anterior. */
        fun seekTime(t: Long) {
            if (sizes.n == 0) {
                start = t
                next = t
                return
            }
            val delta = t - next
            if (delta == 0L) return
            val last = (durs[sizes.n - 1].toLong() and U32) + delta
            if (last < 0) return // tfdt incoherente (retrocede): se acumulan duraciones
            if (last > U32) bad("salto de tiempo imposible")
            durs.a[sizes.n - 1] = last.toInt()
            next = t
            total += delta
        }
    }

    private class Movie(
        val fragmented: Boolean,
        val ftyp: ByteArray,
        val moov: Box,
        val tracks: List<Track>
    ) {
        fun info(): Info {
            var n = 0L
            var bytes = 0L
            var ms = 0L
            for (t in tracks) {
                n += t.sizes.n
                for (i in 0 until t.sizes.n) bytes += t.sizes[i]
                ms = maxOf(ms, scale(t.total, 1000, t.timescale))
            }
            val video = tracks.firstOrNull { it.isVideo }?.sizes?.n?.toLong() ?: 0L
            return Info(fragmented, tracks.size, n, ms, bytes, video)
        }
    }

    private fun scale(v: Long, to: Long, from: Long): Long = v / from * to + (v % from * to + from / 2) / from

    // ---------------------------------------------------------------- lectura

    private fun parse(f: RandomAccessFile): Movie {
        val top = scan(f)
        val moovs = top.filter { it.type == "moov" }
        if (moovs.isEmpty()) throw IOException("El archivo no tiene índice (moov); no se puede leer.")
        if (moovs.size > 1) throw IOException("El archivo tiene varios índices (videos pegados); no se puede convertir.")
        val moov = load(f, moovs[0], 256L shl 20)
        val kids = moov.children()
        val mvex = kids.firstOrNull { it.type == "mvex" }
        val fragmented = mvex != null || top.any { it.type == "moof" }
        kids.firstOrNull { it.type == "mvhd" } ?: bad("falta la caja 'mvhd'")

        val tracks = kids.filter { it.type == "trak" }.map { readTrak(it) }
        if (tracks.isEmpty()) bad("no hay pistas")
        if (tracks.map { it.id }.toSet().size != tracks.size) bad("pistas repetidas")
        val byId = tracks.associateBy { it.id }
        mvex?.children()?.filter { it.type == "trex" }?.forEach {
            val d = it.data()
            d.int
            val t = byId[d.int]
            val v = IntArray(4) { d.int }
            t?.trex = v
        }

        for (t in top) {
            when (t.type) {
                "moof" -> readMoof(load(f, t, 64L shl 20), t.start, byId)
                "sidx" -> checkSidx(load(f, t, 16L shl 20), t.end, f.length())
            }
        }

        val ftyp = top.firstOrNull { it.type == "ftyp" }?.let { load(f, it, 4096).raw() }
            ?: box("ftyp", "isom".ascii(), int(512), "isomiso2avc1mp41".ascii())

        validate(tracks, top.filter { it.type == "mdat" }, fragmented)
        mvex?.child("mehd")?.let { checkMehd(it, moov.need("mvhd"), tracks) }
        return Movie(fragmented, ftyp, moov, tracks)
    }

    private fun readTrak(trak: Box): Track {
        val tkhd = trak.need("tkhd").data()
        val v = tkhd.get(0).toInt()
        val id = tkhd.getInt(if (v == 1) 20 else 12)
        val mdia = trak.need("mdia")
        val mdhd = mdia.need("mdhd").data()
        val ts = mdhd.getInt(if (mdhd.get(0).toInt() == 1) 20 else 12).toLong() and U32
        if (ts == 0L) bad("escala de tiempo cero")
        val minf = mdia.need("minf")
        minf.child("dinf")?.child("dref")?.let { dref ->
            boxes(dref.buf, dref.body + 8, dref.end).forEach {
                if (it.data().getInt(0) and 1 == 0) throw IOException("El video usa datos en otro archivo; no se puede convertir.")
            }
        }
        val stbl = minf.need("stbl")
        val stsd = stbl.need("stsd")
        boxes(stsd.buf, stsd.body + 8, stsd.end).forEach {
            if (it.type == "encv" || it.type == "enca") throw IOException("El video está cifrado; no se puede convertir.")
        }
        val t = Track(id, trak, ts)
        readStbl(stbl, t)
        return t
    }

    private fun ByteBuffer.count(entry: Int): Int {
        val n = int
        if (n < 0 || n.toLong() * entry > remaining()) bad("una tabla está cortada")
        return n
    }

    private fun table(b: Box): ByteBuffer = b.data().also { it.int }

    /** Muestras que ya vienen descritas en el moov. */
    private fun readStbl(stbl: Box, t: Track) {
        if (stbl.child("stz2") != null) throw IOException("Formato de tabla 'stz2' no soportado.")
        val stsz = stbl.child("stsz")?.let { table(it) } ?: return
        val fixed = stsz.int
        val n = if (fixed == 0) stsz.count(4) else stsz.int
        if (n == 0) return
        if (n < 0 || n > MAX_SAMPLES) bad("demasiadas muestras")
        val sizes = IntArray(n) { if (fixed == 0) stsz.int else fixed }

        val durs = IntArray(n)
        var i = 0
        table(stbl.need("stts")).let { b ->
            repeat(b.count(8)) {
                val c = b.int
                val d = b.int
                if (c < 0 || c > n - i) bad("tabla de tiempos incoherente")
                durs.fill(d, i, i + c)
                i += c
            }
        }
        if (i != n) bad("tabla de tiempos incompleta")

        val ctos = IntArray(n)
        stbl.child("ctts")?.let { box ->
            val b = table(box)
            var j = 0
            repeat(b.count(8)) {
                val c = b.int
                val d = b.int
                if (c < 0 || c > n - j) bad("tabla de composición incoherente")
                ctos.fill(d, j, j + c)
                j += c
            }
            if (j != n) bad("tabla de composición incompleta")
        }

        val stss = stbl.child("stss")
        val keys = BooleanArray(n) { stss == null }
        stss?.let { box ->
            val b = table(box)
            repeat(b.count(4)) { keys[b.int - 1] = true }
        }

        val co = stbl.child("stco")
        val offsets: LongArray = if (co != null) {
            val b = table(co)
            LongArray(b.count(4)) { b.int.toLong() and U32 }
        } else {
            val b = table(stbl.need("co64"))
            LongArray(b.count(8)) { b.long }
        }

        val stsc = table(stbl.need("stsc"))
        val e = stsc.count(12)
        val first = IntArray(e)
        val per = IntArray(e)
        for (k in 0 until e) {
            first[k] = stsc.int
            per[k] = stsc.int
            if (stsc.int != 1) multiDesc()
            if (first[k] < 1 || per[k] < 0 || (k > 0 && first[k] <= first[k - 1])) bad("tabla de bloques incoherente")
        }
        if (e == 0 || first[0] != 1) bad("tabla de bloques incoherente")

        var s = 0
        var k = 0
        for (c in offsets.indices) {
            if (k + 1 < e && c + 1 >= first[k + 1]) k++
            val count = per[k]
            if (count > n - s) bad("tabla de bloques incoherente")
            var bytes = 0L
            repeat(count) {
                bytes += sizes[s]
                t.sample(sizes[s], durs[s].toLong() and U32, ctos[s], keys[s])
                s++
            }
            if (count > 0) t.chunks.add(Chunk(offsets[c], bytes, count))
        }
        if (s != n) bad("faltan bloques para algunas muestras")
    }

    private fun multiDesc(): Nothing =
        throw IOException("El video usa varias descripciones de muestra; no se puede convertir sin perder datos.")

    private fun readMoof(moof: Box, moofStart: Long, tracks: Map<Int, Track>) {
        var prevEnd = moofStart
        for (traf in moof.children().filter { it.type == "traf" }) {
            val kids = traf.children()
            if (kids.any { it.type == "senc" || it.type == "saiz" || it.type == "saio" })
                throw IOException("El video está cifrado o trae datos auxiliares; no se puede convertir.")
            val h = traf.need("tfhd").data()
            val flags = h.int and 0xFFFFFF
            val track = tracks[h.int] ?: bad("un fragmento pertenece a una pista desconocida")
            val trex = track.trex
            val baseOffset = if (flags and 0x01 != 0) h.long else null
            val desc = if (flags and 0x02 != 0) h.int else trex?.get(0) ?: 1
            val defDur = if (flags and 0x08 != 0) h.int else trex?.get(1)
            val defSize = if (flags and 0x10 != 0) h.int else trex?.get(2)
            val defFlags = if (flags and 0x20 != 0) h.int else trex?.get(3)
            val base = baseOffset ?: if (flags and 0x20000 != 0) moofStart else prevEnd

            val tfdt = kids.firstOrNull { it.type == "tfdt" }?.data()
            val time = tfdt?.let { if (it.get(0).toInt() == 1) it.getLong(4) else it.getInt(4).toLong() and U32 }
            if (time != null) {
                if (time < 0) bad("tiempo inválido")
                track.seekTime(time)
            }

            val truns = kids.filter { it.type == "trun" }
            if (flags and 0x10000 != 0) {
                if (truns.any { it.data().getInt(4) != 0 }) bad("fragmento vacío con muestras")
                if (time == null && defDur != null) track.seekTime(track.next + (defDur.toLong() and U32))
            }

            var pos = base
            for (trun in truns) {
                val r = trun.data()
                val f = r.int and 0xFFFFFF
                val count = r.int
                if (f and 0x01 != 0) pos = base + r.int
                val firstFlags = if (f and 0x04 != 0) r.int else null
                val entry = Integer.bitCount(f and 0xF00) * 4
                if (count < 0 || count > MAX_SAMPLES || count.toLong() * entry > r.remaining()) bad("fragmento cortado")
                if (count == 0) continue
                if (desc != 1) multiDesc()
                var bytes = 0L
                for (i in 0 until count) {
                    val dur = if (f and 0x100 != 0) r.int else defDur ?: bad("muestras sin duración")
                    val size = if (f and 0x200 != 0) r.int else defSize?.takeIf { it > 0 } ?: bad("muestras sin tamaño")
                    var sf = if (f and 0x400 != 0) r.int else null
                    if (i == 0 && firstFlags != null) sf = firstFlags
                    val cto = if (f and 0x800 != 0) r.int else 0
                    val s = sf ?: defFlags ?: 0
                    track.sample(size, dur.toLong() and U32, cto, s and 0x10000 == 0)
                    bytes += size
                }
                track.chunks.add(Chunk(pos, bytes, count))
                pos += bytes
            }
            prevEnd = pos
        }
    }

    /** Si mehd anuncia bastante más duración de la que hay, faltan fragmentos. */
    private fun checkMehd(mehd: Box, mvhd: Box, tracks: List<Track>) {
        val d = mehd.data()
        val expected = if (d.int ushr 24 == 1) d.long else d.int.toLong() and U32
        val md = mvhd.data()
        val movieScale = md.getInt(if (md.get(0).toInt() == 1) 20 else 12).toLong() and U32
        if (expected <= 0 || expected == U32 || movieScale == 0L) return
        val have = tracks.maxOf { scale(it.start + it.total, 1000, it.timescale) }
        if (scale(expected, 1000, movieScale) > have + 2000) bad("faltan fragmentos al final")
    }

    /** Si el índice sidx promete más datos de los que hay, el archivo está cortado. */
    private fun checkSidx(sidx: Box, sidxEnd: Long, length: Long) {
        val d = sidx.data()
        val v = d.int ushr 24
        d.int
        d.int
        val first = if (v == 0) {
            d.int
            d.int.toLong() and U32
        } else {
            d.long
            d.long
        }
        d.short
        var end = sidxEnd + first
        repeat(d.short.toInt() and 0xFFFF) {
            end += d.int.toLong() and 0x7FFFFFFF
            d.int
            d.int
        }
        if (end > length) bad("faltan fragmentos al final")
    }

    private fun validate(tracks: List<Track>, mdats: List<Top>, fragmented: Boolean) {
        if (tracks.all { it.sizes.n == 0 }) bad("no contiene muestras de video ni audio")
        val used = Array(mdats.size) { ArrayList<Chunk>() }
        for (t in tracks) for (c in t.chunks) {
            var lo = 0
            var hi = mdats.size - 1
            var found = -1
            while (lo <= hi) {
                val m = (lo + hi) / 2
                if (mdats[m].start + mdats[m].hdr <= c.offset) {
                    found = m
                    lo = m + 1
                } else hi = m - 1
            }
            if (found < 0 || c.offset > mdats[found].end || c.bytes > mdats[found].end - c.offset)
                bad("hay muestras fuera de los datos del video")
            used[found].add(c)
        }
        if (!fragmented) return
        // Datos sin índice = un fragmento ilegible: convertir perdería contenido.
        for ((i, m) in mdats.withIndex()) {
            var pos = m.start + m.hdr
            var loose = 0L
            for (c in used[i].sortedBy { it.offset }) {
                if (c.offset < pos) bad("hay muestras encimadas")
                loose += c.offset - pos
                pos = c.offset + c.bytes
            }
            loose += m.end - pos
            if (loose > SLACK) bad("hay $loose bytes de video que ningún índice describe")
        }
    }

    // ---------------------------------------------------------------- escritura de cajas

    private fun String.ascii() = toByteArray(Charsets.ISO_8859_1)
    private fun int(v: Int): ByteArray = ByteBuffer.allocate(4).putInt(v).array()

    private fun bytes(block: DataOutputStream.() -> Unit): ByteArray {
        val o = ByteArrayOutputStream()
        DataOutputStream(o).block()
        return o.toByteArray()
    }

    private fun box(type: String, vararg parts: ByteArray): ByteArray {
        val size = 8L + parts.sumOf { it.size.toLong() }
        if (size > Int.MAX_VALUE) bad("índice demasiado grande")
        val b = ByteBuffer.allocate(size.toInt()).putInt(size.toInt()).put(type.ascii())
        parts.forEach { b.put(it) }
        return b.array()
    }

    private fun full(type: String, version: Int = 0, block: DataOutputStream.() -> Unit) =
        box(type, bytes { writeInt(version shl 24); block() })

    /** Tabla de pares (cantidad, valor) comprimida por repetición. */
    private fun runs(type: String, version: Int, values: Ints) = full(type, version) {
        val pairs = Ints()
        var i = 0
        while (i < values.n) {
            var j = i + 1
            while (j < values.n && values[j] == values[i]) j++
            pairs.add(j - i)
            pairs.add(values[i])
            i = j
        }
        writeInt(pairs.n / 2)
        for (k in 0 until pairs.n) writeInt(pairs[k])
    }

    private fun stbl(t: Track, offsets: LongArray, co64: Boolean): ByteArray {
        val old = t.trak.need("mdia").need("minf").need("stbl")
        val n = t.sizes.n
        val out = ArrayList<ByteArray>()
        out.add(old.need("stsd").raw())
        out.add(runs("stts", 0, t.durs))
        val anyCto = (0 until n).any { t.ctos[it] != 0 }
        if (anyCto) out.add(runs("ctts", if ((0 until n).any { t.ctos[it] < 0 }) 1 else 0, t.ctos))
        val keys = (0 until n).count { t.sync[it] == 1 }
        if (keys != n) out.add(full("stss") {
            writeInt(keys)
            for (i in 0 until n) if (t.sync[i] == 1) writeInt(i + 1)
        })
        out.add(full("stsz") {
            writeInt(0)
            writeInt(n)
            for (i in 0 until n) writeInt(t.sizes[i])
        })
        out.add(full("stsc") {
            val e = t.chunks.indices.filter { it == 0 || t.chunks[it].count != t.chunks[it - 1].count }
            writeInt(e.size)
            for (i in e) {
                writeInt(i + 1)
                writeInt(t.chunks[i].count)
                writeInt(1)
            }
        })
        out.add(full(if (co64) "co64" else "stco") {
            writeInt(offsets.size)
            for (o in offsets) if (co64) writeLong(o) else writeInt(o.toInt())
        })
        return box("stbl", *out.toTypedArray())
    }

    /** Reescribe mvhd/tkhd/mdhd cambiando solo la duración (pasa a versión 1 si no cabe). */
    private fun withDuration(old: Box, duration: Long): ByteArray {
        val d = old.data()
        val vf = d.int
        val v1 = vf ushr 24 == 1
        fun time() = if (v1) d.long else d.int.toLong() and U32
        val created = time()
        val modified = time()
        val isTkhd = old.type == "tkhd"
        val a = d.int // timescale o track_ID
        val b = if (isTkhd) d.int else 0
        time() // duración anterior
        val rest = ByteArray(d.remaining()).also { d.get(it) }
        val big = v1 || duration > U32 || created > U32 || modified > U32
        return box(old.type, bytes {
            writeInt((vf and 0xFFFFFF) or (if (big) 1 shl 24 else 0))
            fun put(x: Long) = if (big) writeLong(x) else writeInt(x.toInt())
            put(created)
            put(modified)
            writeInt(a)
            if (isTkhd) writeInt(b)
            put(duration)
            write(rest)
        })
    }

    private class Edit(var duration: Long, val time: Long, val rate: Int)

    /** Devuelve la caja edts (o null) y la duración de la pista en la escala de la película. */
    private fun edits(movie: Movie, t: Track, movieScale: Long, delay: Long): Pair<ByteArray?, Long> {
        val media = scale(t.total, movieScale, t.timescale)
        val old = t.trak.child("edts")
        val list = ArrayList<Edit>()
        old?.child("elst")?.let { e ->
            val d = e.data()
            val v1 = d.int ushr 24 == 1
            repeat(d.count(if (v1) 20 else 12)) {
                val dur = if (v1) d.long else d.int.toLong() and U32
                val time = if (v1) d.long else d.int.toLong()
                list.add(Edit(dur, time, d.int))
            }
        }
        var changed = false
        // En un fMP4 la duración de la lista de edición está en 0 o solo cubre el primer fragmento.
        val last = list.lastOrNull()
        if (movie.fragmented && last != null && last.time >= 0 && t.sizes.n > 0) {
            var dts = t.start
            var end = 0L
            for (i in 0 until t.sizes.n) {
                val dur = t.durs[i].toLong() and U32
                end = maxOf(end, dts + t.ctos[i] + dur)
                dts += dur
            }
            val need = scale(maxOf(0L, end - t.start - last.time), movieScale, t.timescale)
            if (need > last.duration) {
                last.duration = need
                changed = true
            }
        }
        if (delay > 0 && list.none { it.time == -1L }) {
            if (list.isEmpty()) list.add(Edit(media, 0, 0x10000))
            list.add(0, Edit(delay, -1, 0x10000))
            changed = true
        }
        val total = if (list.isEmpty()) media else list.sumOf { it.duration }
        if (!changed) return old?.raw() to total
        val v1 = list.any { it.duration > U32 || it.time > Int.MAX_VALUE }
        return box("edts", full("elst", if (v1) 1 else 0) {
            writeInt(list.size)
            for (e in list) {
                if (v1) {
                    writeLong(e.duration)
                    writeLong(e.time)
                } else {
                    writeInt(e.duration.toInt())
                    writeInt(e.time.toInt())
                }
                writeInt(e.rate)
            }
        }) to total
    }

    private fun buildMoov(movie: Movie, offsets: List<LongArray>, co64: Boolean): ByteArray {
        val mvhd = movie.moov.need("mvhd")
        val md = mvhd.data()
        val movieScale = md.getInt(if (md.get(0).toInt() == 1) 20 else 12).toLong() and U32
        if (movieScale == 0L) bad("escala de tiempo cero")
        // Retraso de cada pista respecto de la que empieza primero.
        val base = movie.tracks.filter { it.sizes.n > 0 }.minOf { it.start.toDouble() / it.timescale }

        var longest = 0L
        val traks = movie.tracks.mapIndexed { index, t ->
            val delay = if (t.sizes.n == 0) 0L else Math.round((t.start.toDouble() / t.timescale - base) * movieScale)
            val (edts, duration) = edits(movie, t, movieScale, delay)
            longest = maxOf(longest, duration)
            val mdia = t.trak.need("mdia")
            val minf = mdia.need("minf")
            val newMinf = box("minf", *minf.children().map {
                if (it.type == "stbl") stbl(t, offsets[index], co64) else it.raw()
            }.toTypedArray())
            val newMdia = box("mdia", *mdia.children().map {
                when (it.type) {
                    "mdhd" -> withDuration(it, t.total)
                    "minf" -> newMinf
                    else -> it.raw()
                }
            }.toTypedArray())
            val parts = ArrayList<ByteArray>()
            for (c in t.trak.children()) {
                when (c.type) {
                    "tkhd" -> {
                        parts.add(withDuration(c, duration))
                        edts?.let { parts.add(it) }
                    }
                    "edts" -> {}
                    "mdia" -> parts.add(newMdia)
                    else -> parts.add(c.raw())
                }
            }
            box("trak", *parts.toTypedArray())
        }

        var next = 0
        val parts = ArrayList<ByteArray>()
        for (c in movie.moov.children()) {
            when (c.type) {
                "mvhd" -> {
                    val h = withDuration(c, longest)
                    val id = movie.tracks.maxOf { it.id } + 1
                    ByteBuffer.wrap(h).putInt(h.size - 4, id)
                    parts.add(h)
                    parts.addAll(traks)
                    next++
                }
                "trak", "mvex" -> {}
                else -> parts.add(c.raw())
            }
        }
        if (next != 1) bad("cabecera de película repetida")
        return box("moov", *parts.toTypedArray())
    }

    // ---------------------------------------------------------------- copia y verificación

    private fun checkCancel(cancelled: () -> Boolean) {
        if (cancelled()) throw InterruptedException("Cancelado")
    }

    private fun write(
        input: RandomAccessFile,
        movie: Movie,
        dst: File,
        progress: (Float) -> Unit,
        cancelled: () -> Boolean
    ): Long {
        checkCancel(cancelled)
        // Orden de escritura: mezcla por posición original, sin alterar el orden dentro de cada pista.
        val order = ArrayList<Pair<Int, Int>>()
        val head = IntArray(movie.tracks.size)
        while (true) {
            var best = -1
            var min = Long.MAX_VALUE
            movie.tracks.forEachIndexed { i, t ->
                if (head[i] < t.chunks.size && t.chunks[head[i]].offset < min) {
                    best = i
                    min = t.chunks[head[i]].offset
                }
            }
            if (best < 0) break
            order.add(best to head[best]++)
        }
        val total = movie.info().dataBytes
        val mdatHeader = if (total + 8 > U32) 16 else 8
        val relative = movie.tracks.map { LongArray(it.chunks.size) }
        var pos = 0L
        for ((t, c) in order) {
            relative[t][c] = pos
            pos += movie.tracks[t].chunks[c].bytes
        }

        fun absolute(start: Long) = relative.map { a -> LongArray(a.size) { a[it] + start } }
        var co64 = false
        var moovSize = buildMoov(movie, relative, false).size
        if (movie.ftyp.size + moovSize + mdatHeader + total > U32) {
            co64 = true
            moovSize = buildMoov(movie, relative, true).size
        }
        val start = movie.ftyp.size.toLong() + moovSize + mdatHeader
        val moov = buildMoov(movie, absolute(start), co64)
        check(moov.size == moovSize)

        val crc = CRC32()
        RandomAccessFile(dst, "rw").use { out ->
            out.setLength(0)
            out.write(movie.ftyp)
            out.write(moov)
            val h = ByteBuffer.allocate(mdatHeader)
            if (mdatHeader == 16) h.putInt(1).put("mdat".ascii()).putLong(total + 16)
            else h.putInt((total + 8).toInt()).put("mdat".ascii())
            out.write(h.array())

            val buf = ByteArray(BUF)
            var copied = 0L
            // Bloques contiguos del original se leen juntos.
            var i = 0
            while (i < order.size) {
                val first = movie.tracks[order[i].first].chunks[order[i].second]
                var length = first.bytes
                i++
                while (i < order.size) {
                    val c = movie.tracks[order[i].first].chunks[order[i].second]
                    if (c.offset != first.offset + length) break
                    length += c.bytes
                    i++
                }
                input.seek(first.offset)
                while (length > 0) {
                    checkCancel(cancelled)
                    val n = minOf(length, BUF.toLong()).toInt()
                    input.readFully(buf, 0, n)
                    out.write(buf, 0, n)
                    crc.update(buf, 0, n)
                    length -= n
                    copied += n
                    progress((copied.toDouble() / total * 0.85).toFloat())
                }
            }
            out.fd.sync()
        }
        return crc.value
    }

    /** Relee la copia: mismas muestras, mismos bytes (CRC) y misma duración. */
    private fun verify(
        dst: File,
        expected: Info,
        crc: Long,
        progress: (Float) -> Unit,
        cancelled: () -> Boolean
    ): Info = RandomAccessFile(dst, "r").use { f ->
        val got = parse(f).info()
        if (got.fragmented || got.tracks != expected.tracks || got.samples != expected.samples ||
            got.dataBytes != expected.dataBytes || kotlin.math.abs(got.durationMs - expected.durationMs) > 1
        ) throw IOException("La copia no coincide con el original; se descartó.")
        val mdat = scan(f).single { it.type == "mdat" }
        val check = CRC32()
        val buf = ByteArray(BUF)
        val total = mdat.size - mdat.hdr
        var left = total
        f.seek(mdat.start + mdat.hdr)
        while (left > 0) {
            checkCancel(cancelled)
            val n = minOf(left, BUF.toLong()).toInt()
            f.readFully(buf, 0, n)
            check.update(buf, 0, n)
            left -= n
            progress((0.85 + 0.15 * (total - left) / total).toFloat())
        }
        if (total != expected.dataBytes || check.value != crc)
            throw IOException("La copia no coincide con el original; se descartó.")
        got
    }
}
