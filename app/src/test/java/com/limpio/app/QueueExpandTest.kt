package com.limpio.app

import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class QueueExpandTest {
    @get:Rule val tmp = TemporaryFolder()

    @Test fun unSoloVideoUsaSuCarpeta() {
        val d = tmp.newFolder("Videos")
        listOf("c.mp4", "a.mp4", "B.mkv", "nota.txt", "foto.jpg", ".oculto.mp4").forEach { java.io.File(d, it).writeText("x") }
        val (list, i) = QueueExpand.folderQueue(java.io.File(d, "B.mkv").absolutePath, FileKind.VIDEO)
        assertEquals(listOf("a.mp4", "B.mkv", "c.mp4"), list.map { it.substringAfterLast('/') })
        assertEquals(1, i)
    }

    @Test fun musicaSoloAudio() {
        val d = tmp.newFolder("Musica")
        listOf("2.mp3", "1.flac", "v.mp4").forEach { java.io.File(d, it).writeText("x") }
        val (list, i) = QueueExpand.folderQueue(java.io.File(d, "2.mp3").absolutePath, FileKind.AUDIO)
        assertEquals(listOf("1.flac", "2.mp3"), list.map { it.substringAfterLast('/') })
        assertEquals(1, i)
    }

    @Test fun carpetaSeguraNoSeExpande() {
        val d = tmp.newFolder("cache", "vault_open")
        listOf("a.mp4", "b.mp4").forEach { java.io.File(d, it).writeText("x") }
        val (list, i) = QueueExpand.folderQueue(java.io.File(d, "b.mp4").absolutePath, FileKind.VIDEO)
        assertEquals(1, list.size); assertEquals(0, i)
    }
}
