package com.limpio.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class FileMoveTest {
    @get:Rule
    val tmp = TemporaryFolder()

    private fun file(name: String, text: String) = File(tmp.root, name).apply { writeText(text) }

    @Test
    fun nuncaReemplaza() {
        val a = file("a.jpg", "ANTES")
        val b = file("b.jpg", "DESPUES")
        assertFalse(FileMove.move(b, a))
        assertFalse(FileMove.copy(b, a))
        assertEquals("ANTES", a.readText())
        assertEquals("DESPUES", b.readText())
        assertEquals("a (1).jpg", FileMove.uniqueTarget(tmp.root, "a.jpg").name)
    }

    @Test
    fun mueveYCopia() {
        val a = file("a.txt", "hola")
        val c = File(tmp.root, "c.txt")
        assertTrue(FileMove.copy(a, c))
        assertTrue(FileMove.move(a, File(tmp.root, "m.txt")))
        assertFalse(a.exists())
        assertEquals("hola", c.readText())
    }

    @Test
    fun copiaFallidaNoDejaRestos() {
        val to = File(tmp.root, "destino.txt")
        assertFalse(FileMove.copy(File(tmp.root, "no_existe"), to))
        assertFalse(to.exists())
    }
}
