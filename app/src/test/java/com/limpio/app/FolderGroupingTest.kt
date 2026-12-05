package com.limpio.app

import org.junit.Assert.assertEquals
import org.junit.Test

class FolderGroupingTest {
    private fun e(p: String, size: Long, mod: Long = 0) = Entry(p, p.substringAfterLast('/'), false, size, mod, 0, false, false)

    private val list = listOf(
        e("/s/DCIM/Camera/a.mp4", 100, 1), e("/s/DCIM/Camera/b.mp4", 100, 5), e("/s/DCIM/Camera/c.mp4", 100, 3),
        e("/s/WhatsApp/Video/x.mp4", 900), e("/s/Movies/z.mp4", 50), e("/s/Movies/y.mp4", 50),
    )

    @Test fun agrupaYCuenta() {
        val g = FolderGrouping.group(list, GroupSort.COUNT)
        assertEquals(listOf("Camera", "Movies", "Video"), g.map { it.name })
        assertEquals(3, g[0].count)
        assertEquals(300L, g[0].size)
        assertEquals("/s/DCIM/Camera/b.mp4", g[0].samples.first()) // la más reciente primero
    }

    @Test fun ordenaPorTamañoYNombre() {
        assertEquals("Video", FolderGrouping.group(list, GroupSort.SIZE).first().name)
        assertEquals(listOf("Camera", "Movies", "Video"), FolderGrouping.group(list, GroupSort.NAME).map { it.name })
    }

    @Test fun maximoCuatroMiniaturas() {
        val many = (1..9).map { e("/s/A/$it.jpg", 1, it.toLong()) }
        assertEquals(4, FolderGrouping.group(many, GroupSort.COUNT).single().samples.size)
    }
}
