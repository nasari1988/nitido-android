package com.limpio.app

import org.junit.Assert.assertEquals
import org.junit.Test

class PairsJoinTest {
    @Test fun juntaPorNombreYOrdena() {
        val (b, a, keys) = PairsJoin.join(
            listOf("/x/Antes/0002.jpg", "/x/Antes/0001.png", "/x/Antes/10000.jpg"),
            listOf("/x/Después/0001.jpg", "/x/Después/0003.jpg", "/x/Después/10000.webp")
        )
        assertEquals(listOf("0001", "0002", "0003", "10000"), keys)
        assertEquals("/x/Antes/0001.png", b["0001"])
        assertEquals("/x/Después/0001.jpg", a["0001"])
        assertEquals(null, a["0002"])
        assertEquals(null, b["0003"])
    }
}
