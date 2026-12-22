package com.limpio.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VideoConvertMathTest {

    private fun target(w: Int, h: Int, fps: Float = 30f, source: Int = 0, mode: ConvertMode = ConvertMode.HEVC) =
        ConvertMath.targetVideoBitrate(mode, w, h, fps, source)

    private fun probe(
        videoMime: String? = "video/avc", bitrate: Int = 10_000_000, audioMime: String? = "audio/mp4a-latm",
        size: Long = 80_000_000, durationMs: Long = 60_000
    ) = VideoProbe(
        "/v.mp4", size, durationMs, videoMime, 1920, 1080, 30f, bitrate,
        audioMime, true, true, false, 0
    )

    @Test
    fun bitratePorResolucion() {
        assertEquals(2_000_000, target(1280, 720))
        assertEquals(4_500_000, target(1920, 1080))
        assertEquals(4_500_000, target(1920, 1088))
        assertEquals(8_000_000, target(2560, 1440))
        assertEquals(14_000_000, target(3840, 2160))
        assertTrue(target(640, 360) < target(1280, 720))
    }

    @Test
    fun verticalUsaElLadoCorto() {
        assertEquals(target(1920, 1080), target(1080, 1920))
    }

    @Test
    fun cuadrosPorSegundo() {
        assertEquals(6_750_000, target(1920, 1080, 60f))
        assertEquals(6_750_000, target(1920, 1080, 120f))
        assertEquals(4_050_000, target(1920, 1080, 24f))
        assertEquals(4_050_000, target(1920, 1080, 10f))
        assertEquals(4_500_000, target(1920, 1080, 0f))
    }

    @Test
    fun h264PideMas() {
        assertEquals(7_200_000, target(1920, 1080, mode = ConvertMode.H264))
    }

    @Test
    fun nuncaSuperaElOrigen() {
        assertEquals(2_850_000, target(1920, 1080, source = 3_000_000))
        assertEquals(2_850_000, target(1920, 1080, source = 3_000_000, mode = ConvertMode.H264))
        assertEquals(4_500_000, target(1920, 1080, source = 20_000_000))
    }

    @Test
    fun tamanoEstimado() {
        // (4,5 M + 160 k) × 60 s / 8 + 1 %
        assertEquals(35_299_500L, ConvertMath.estimateBytes(probe(), ConvertMode.HEVC))
        assertTrue(ConvertMath.estimateBytes(probe(), ConvertMode.H264) > 35_299_500L)
        assertEquals(80_000_000L, ConvertMath.estimateBytes(probe(), ConvertMode.FIX))
        assertEquals(80_000_000L, ConvertMath.estimateBytes(probe(durationMs = 0), ConvertMode.HEVC))
        // Audio de ~640 kbps que pasa a 160 k: 3,6 MB menos en un minuto.
        val ac3 = probe(audioMime = "audio/ac3", bitrate = 10_000_000, size = 79_800_000)
        assertEquals(76_200_000L, ConvertMath.estimateBytes(ac3, ConvertMode.FIX))
        assertEquals(80_000_000L, ConvertMath.estimateBytes(probe(audioMime = "audio/ac3", bitrate = 0), ConvertMode.FIX))
    }

    @Test
    fun yaEsEficiente() {
        assertTrue(ConvertMath.alreadyEfficient(probe("video/hevc", 4_000_000)))
        assertTrue(ConvertMath.alreadyEfficient(probe("video/av01", 5_100_000)))
        assertFalse(ConvertMath.alreadyEfficient(probe("video/hevc", 12_000_000)))
        assertFalse(ConvertMath.alreadyEfficient(probe("video/avc", 4_000_000)))
        assertFalse(ConvertMath.alreadyEfficient(probe("video/hevc", 0)))
    }

    @Test
    fun nombreDeSalida() {
        assertEquals("viaje (convertido).mp4", ConvertMath.outputName("viaje.mkv", emptySet()))
        assertEquals("a.b (convertido).mp4", ConvertMath.outputName("a.b.mp4", emptySet()))
        assertEquals("sin_ext (convertido).mp4", ConvertMath.outputName("sin_ext", emptySet()))
        assertEquals(
            "viaje (convertido) 3.mp4",
            ConvertMath.outputName("viaje.mp4", setOf("Viaje (Convertido).mp4", "viaje (convertido) 2.mp4"))
        )
        assertTrue(ConvertMath.outputName("ñ".repeat(200) + ".mp4", emptySet()).toByteArray().size <= 255)
    }
}
