package com.limpio.app

import org.junit.Assert.assertEquals
import org.junit.Test

class BatchRulesTest {
    private fun p(mime: String?, frag: Boolean = false, audio: String? = "audio/mp4a-latm", audioOk: Boolean = true, size: Long = 1_000_000_000, br: Int = 16_000_000) =
        VideoProbe("/v/x.mp4", size, 600_000, mime, 1920, 1080, 30f, br, audio, audioOk, true, frag, 0)

    private fun act(v: VideoProbe) = BatchRules.action(v, BatchRules.problems(v), ConvertMath.estimateBytes(v, ConvertMode.HEVC))

    @Test fun h264SinIndiceSeConvierteEnUnPaso() = assertEquals(BatchAction.CONVERT, act(p("video/avc", frag = true)))
    @Test fun h264ConAc3SeConvierte() = assertEquals(BatchAction.CONVERT, act(p("video/avc", audio = "audio/ac3", audioOk = false)))
    @Test fun h264PesadoSeConvierte() = assertEquals(BatchAction.CONVERT, act(p("video/avc")))
    @Test fun hevcSinIndiceSoloSeArregla() = assertEquals(BatchAction.FIX, act(p("video/hevc", frag = true)))
    @Test fun hevcConAc3SoloSeArregla() = assertEquals(BatchAction.FIX, act(p("video/hevc", audio = "audio/ac3", audioOk = false)))
    @Test fun hevcSanoNoSeToca() = assertEquals(BatchAction.NONE, act(p("video/hevc")))
    @Test fun av1SanoNoSeToca() = assertEquals(BatchAction.NONE, act(p("video/av01")))
    @Test fun h264YaLigeroNoSeToca() = assertEquals(BatchAction.NONE, act(p("video/avc", size = 150_000_000, br = 2_000_000)))

    @Test fun problemas() {
        assertEquals(listOf("sin índice", "audio AC-3 no compatible"), BatchRules.problems(p("video/avc", frag = true, audio = "audio/ac3", audioOk = false)))
        assertEquals(emptyList<String>(), BatchRules.problems(p("video/avc")))
    }
}
