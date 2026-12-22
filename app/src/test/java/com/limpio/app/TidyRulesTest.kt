package com.limpio.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class TidyRulesTest {
    @Test
    fun agrupaCopiasConSuOriginal() = assertEquals(
        listOf(TidyGroup("1_49.MP4", listOf("1_49 (convertido) 2.mp4", "1_49 (convertido).mp4"))),
        TidyRules.groups(listOf("1_49.MP4", "1_49 (convertido).mp4", "1_49 (convertido) 2.mp4", "otro.mp4", "1_49.txt"))
    )

    @Test
    fun sinOriginalOConVariosNoToca() {
        assertTrue(TidyRules.groups(listOf("a (convertido).mp4")).isEmpty())
        assertTrue(TidyRules.groups(listOf("a.mkv", "a.mp4", "a (convertido).mp4")).isEmpty())
    }

    /** Con .MP4 la app creía que "video.mp4" era otro archivo y dejaba la copia al lado. */
    @Test
    fun mayusculasEnLaExtensionSonElMismoArchivo() {
        assertTrue(FileMove.same(File("/v/a.MP4"), File("/v/a.mp4")))
        assertFalse(FileMove.same(File("/v/a.MP4"), File("/v/b.mp4")))
    }
}
