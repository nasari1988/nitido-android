package com.limpio.app

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer

class FragMp4Test {
    @get:Rule
    val tmp = TemporaryFolder()

    private fun fixture(name: String) =
        File(javaClass.classLoader!!.getResource("fmp4/$name")!!.toURI())

    /** Contenido de todas las cajas mdat, en orden. */
    private fun media(file: File): ByteArray {
        val data = file.readBytes()
        val out = ByteArrayOutputStream()
        var p = 0
        while (p < data.size) {
            val size = ByteBuffer.wrap(data, p, 4).int
            if (String(data, p + 4, 4) == "mdat") out.write(data, p + 8, size - 8)
            p += size
        }
        return out.toByteArray()
    }

    private fun roundTrip(name: String) {
        val src = fixture(name)
        val original = src.readBytes()
        val before = FragMp4.probe(src)
        assertTrue(before.fragmented)
        assertEquals(2, before.tracks)

        val dst = File(tmp.root, "out.mp4")
        var last = 0f
        val written = FragMp4.defragment(src, dst, progress = { last = it })
        val after = FragMp4.probe(dst)

        assertFalse(after.fragmented)
        assertEquals(written, after)
        assertEquals(before.tracks, after.tracks)
        assertEquals(before.samples, after.samples)
        assertEquals(before.dataBytes, after.dataBytes)
        assertTrue(kotlin.math.abs(before.durationMs - after.durationMs) <= 1)
        assertEquals(1f, last)
        // ffmpeg escribe las muestras seguidas: los datos deben quedar idénticos.
        assertArrayEquals(media(src), media(dst))
        assertArrayEquals(original, src.readBytes())
    }

    @Test
    fun defaultBaseIsMoof() = roundTrip("frag_dbm.mp4")

    @Test
    fun withoutDefaultBaseIsMoof() = roundTrip("frag_nodbm.mp4")

    @Test
    fun samplesInMoovAndFragments() = roundTrip("frag_moov.mp4")

    /** 131 cuadros a 30 cps con audio más largo: duración × cps esperaba 141 y rechazaba un video completo. */
    @Test
    fun cuentaCuadrosRealesAunqueElAudioDureMas() {
        val src = fixture("frag_audio_largo.mp4")
        val info = FragMp4.probe(src)
        assertTrue(info.fragmented)
        assertEquals(131L, info.videoSamples)
        assertEquals(131L, FragMp4.defragment(src, File(tmp.root, "out.mp4")).videoSamples)
    }

    @Test
    fun truncatedThrows() {
        val src = fixture("truncated.mp4")
        val dst = File(tmp.root, "out.mp4")
        assertThrows(IOException::class.java) { FragMp4.probe(src) }
        assertThrows(IOException::class.java) { FragMp4.defragment(src, dst) }
        assertFalse(dst.exists())
    }

    @Test
    fun cancelDeletesOutput() {
        val dst = File(tmp.root, "out.mp4")
        assertThrows(InterruptedException::class.java) {
            FragMp4.defragment(fixture("frag_dbm.mp4"), dst, cancelled = { true })
        }
        assertFalse(dst.exists())
    }

    @Test
    fun neverWritesOverSource() {
        val src = tmp.newFile("src.mp4")
        fixture("frag_dbm.mp4").copyTo(src, overwrite = true)
        val size = src.length()
        assertThrows(IOException::class.java) { FragMp4.defragment(src, src) }
        assertEquals(size, src.length())
    }
}
