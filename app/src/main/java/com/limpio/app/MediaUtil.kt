package com.limpio.app

import java.io.File

/** Una canción de la biblioteca. */
data class Track(
    val path: String,
    val title: String,
    val artist: String,
    val album: String,
    val durationMs: Long,
    val dateAdded: Long = 0,
) {
    val folder: String get() = path.substringBeforeLast('/')
}

/** Un grupo de la biblioteca (álbum, artista o carpeta). */
data class TrackGroup(val name: String, val subtitle: String, val tracks: List<Track>)

object MediaUtil {
    /** 75 000 → "1:15"; 3 723 000 → "1:02:03". */
    fun fmtTime(ms: Long): String {
        val s = (ms.coerceAtLeast(0) / 1000)
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
    }

    val SUB_EXTS = listOf("srt", "vtt", "ass", "ssa")

    /** Subtítulos con el mismo nombre que el video: "pelicula.mp4" → "pelicula.srt" o "pelicula.es.srt". */
    /**
     * [siblings]: nombres de la carpeta ya leídos (para colas grandes: se lee la carpeta una
     * sola vez en lugar de una vez por video).
     */
    fun findSubtitle(video: File, siblings: Collection<String>? = null): File? {
        val base = video.nameWithoutExtension
        val dir = video.parentFile ?: return null
        if (siblings != null) {
            val name = siblings.firstOrNull { n ->
                n.startsWith("$base.") && n.substringAfterLast('.').lowercase() in SUB_EXTS
            } ?: return null
            return File(dir, name)
        }
        SUB_EXTS.forEach { ext ->
            File(dir, "$base.$ext").takeIf { it.isFile }?.let { return it }
        }
        return dir.listFiles()?.firstOrNull { f ->
            f.isFile && f.name.startsWith("$base.") && f.extension.lowercase() in SUB_EXTS
        }
    }

    fun unknown(s: String?, fallback: String) = s?.takeIf { it.isNotBlank() && it != "<unknown>" } ?: fallback

    fun albums(tracks: List<Track>): List<TrackGroup> =
        tracks.groupBy { it.album.lowercase() to it.artist.lowercase() }.values
            .map { g -> TrackGroup(g.first().album, "${g.first().artist} · ${g.size} canciones", g.sortedBy { it.title.lowercase() }) }
            .sortedBy { it.name.lowercase() }

    fun artists(tracks: List<Track>): List<TrackGroup> =
        tracks.groupBy { it.artist.lowercase() }.values
            .map { g ->
                val albums = g.map { it.album }.distinct().size
                TrackGroup(g.first().artist, "$albums álbumes · ${g.size} canciones", g.sortedBy { it.title.lowercase() })
            }
            .sortedBy { it.name.lowercase() }

    fun folders(tracks: List<Track>): List<TrackGroup> =
        tracks.groupBy { it.folder }.entries
            .map { (dir, g) -> TrackGroup(dir.substringAfterLast('/'), "${g.size} canciones", g.sortedBy { it.path.lowercase() }) }
            .sortedBy { it.name.lowercase() }

    /** Nombre corto (para listas). */
    fun audioNameShort(mime: String?): String = audioName(mime).substringBefore(" (")

    /** Nombre fácil de un formato de audio. */
    fun audioName(mime: String?): String = when (mime) {
        null -> "formato desconocido"
        "audio/ac3" -> "AC-3 (Dolby Digital)"
        "audio/eac3", "audio/eac3-joc" -> "E-AC-3 (Dolby Digital Plus)"
        "audio/true-hd" -> "Dolby TrueHD"
        "audio/vnd.dts", "audio/vnd.dts.hd", "audio/vnd.dts.uhd;profile=p2" -> "DTS"
        "audio/mp4a-latm" -> "AAC"
        "audio/mpeg" -> "MP3"
        "audio/opus" -> "Opus"
        "audio/vorbis" -> "Vorbis"
        "audio/flac" -> "FLAC"
        "audio/raw" -> "PCM"
        else -> mime.removePrefix("audio/").uppercase()
    }
}
