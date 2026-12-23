package com.limpio.app

import android.content.Context
import android.media.MediaCodecList
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.view.Surface
import androidx.annotation.OptIn
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.audio.AudioProcessor
import androidx.media3.common.audio.ChannelMixingAudioProcessor
import androidx.media3.common.audio.ChannelMixingMatrix
import androidx.media3.common.util.Clock
import androidx.media3.common.util.UnstableApi
import androidx.media3.decoder.ffmpeg.FfmpegLibrary
import androidx.media3.decoder.ffmpeg.createFfmpegAudioCodec
import androidx.media3.transformer.AudioEncoderSettings
import androidx.media3.transformer.Codec
import androidx.media3.transformer.Composition
import androidx.media3.transformer.DefaultAssetLoaderFactory
import androidx.media3.transformer.DefaultDecoderFactory
import androidx.media3.transformer.DefaultEncoderFactory
import androidx.media3.transformer.EditedMediaItem
import androidx.media3.transformer.EditedMediaItemSequence
import androidx.media3.transformer.Effects
import androidx.media3.transformer.ExportException
import androidx.media3.transformer.ExportResult
import androidx.media3.transformer.ProgressHolder
import androidx.media3.transformer.Transformer
import androidx.media3.transformer.VideoEncoderSettings
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.io.File
import java.io.IOException
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.math.roundToLong

enum class ConvertMode(val label: String) { HEVC("HEVC + AAC"), H264("H.264 + AAC"), FIX("Solo arreglar") }

data class VideoProbe(
    val path: String, val sizeBytes: Long, val durationMs: Long,
    val videoMime: String?, val width: Int, val height: Int, val fps: Float, val videoBitrate: Int, // bitrate bps, 0 if unknown
    val audioMime: String?, val audioSupportedByPhone: Boolean, val audioSupportedByFfmpeg: Boolean,
    val fragmented: Boolean,
    val rotation: Int,
    /** Cuadros reales según el índice (0 = no se sabe). */
    val videoSamples: Long = 0
)

/** Reglas puras (sin clases de Android; se prueban en cada compilación). */
object ConvertMath {
    const val AUDIO_BITRATE = 160_000

    fun targetVideoBitrate(mode: ConvertMode, width: Int, height: Int, fps: Float, sourceBitrate: Int): Int {
        if (mode == ConvertMode.FIX) return maxOf(sourceBitrate, 0)
        val short = minOf(width, height)
        // HEVC a 30 cps según el lado corto (con margen para 1088, 736, etc.).
        val base = when {
            short <= 0 -> 4_500_000
            short <= 360 -> 600_000
            short <= 540 -> 1_100_000
            short <= 800 -> 2_000_000
            short <= 1200 -> 4_500_000
            short <= 1600 -> 8_000_000
            short <= 2400 -> 14_000_000
            else -> 32_000_000
        }
        val rate = if (fps > 0f) fps.coerceIn(24f, 60f) else 30f
        var target = base * (1.0 + (rate - 30f) / 60.0) // 30 → ×1, 60 → ×1,5
        if (mode == ConvertMode.H264) target *= 1.6
        if (sourceBitrate > 0) target = minOf(target, sourceBitrate * 0.95)
        return target.roundToInt()
    }

    fun estimateBytes(p: VideoProbe, mode: ConvertMode): Long {
        if (p.durationMs <= 0) return p.sizeBytes
        val seconds = p.durationMs / 1000.0
        if (mode == ConvertMode.FIX) {
            // AAC pasa sin tocar; sin audio no cambia nada.
            if (p.audioMime == null || p.audioMime == "audio/mp4a-latm" || p.videoBitrate <= 0) return p.sizeBytes
            val audio = p.sizeBytes * 8 / seconds - p.videoBitrate
            if (audio <= 0) return p.sizeBytes
            return maxOf(0L, p.sizeBytes + ((AUDIO_BITRATE - audio) * seconds / 8).roundToLong())
        }
        val video = if (p.videoMime == null) 0
        else targetVideoBitrate(mode, p.width, p.height, p.fps, p.videoBitrate)
        val audio = if (p.audioMime == null) 0 else AUDIO_BITRATE
        return ((video.toLong() + audio) * seconds / 8 * 1.01).roundToLong()
    }

    fun alreadyEfficient(p: VideoProbe): Boolean {
        if (p.videoMime != "video/hevc" && p.videoMime != "video/av01") return false
        if (p.videoBitrate <= 0) return false
        val target = targetVideoBitrate(ConvertMode.HEVC, p.width, p.height, p.fps, p.videoBitrate)
        return p.videoBitrate <= target * 1.15
    }

    fun outputName(srcName: String, existing: Set<String>): String {
        val dot = srcName.lastIndexOf('.')
        var base = if (dot > 0) srcName.substring(0, dot) else srcName
        // El sistema de archivos admite 255 bytes por nombre.
        while (base.toByteArray().size > 220) base = base.dropLast(if (base.last().isLowSurrogate()) 2 else 1)
        // El almacenamiento de Android no distingue mayúsculas.
        val taken = existing.mapTo(HashSet()) { it.lowercase() }
        var name = "$base (convertido).mp4"
        var n = 2
        while (name.lowercase() in taken) name = "$base (convertido) ${n++}.mp4"
        return name
    }
}

/** El codificador del teléfono no pudo (no es falta de espacio ni archivo ilegible): vale la pena otro intento. */
class EncoderException(message: String, cause: Throwable) : IOException(message, cause)

object VideoConvert {

    // ---------------------------------------------------------------- lectura

    @OptIn(markerClass = [UnstableApi::class])
    fun probe(ctx: Context, path: String): VideoProbe {
        val file = File(path)
        val size = file.length()
        val frag = try {
            FragMp4.probe(file)
        } catch (e: IOException) {
            null
        }
        val fragmented = frag?.fragmented == true

        var durationMs = 0L
        var rotation = 0
        var metaWidth = 0
        var metaHeight = 0
        val retriever = MediaMetadataRetriever()
        try {
            retriever.setDataSource(path)
            fun number(key: Int) = retriever.extractMetadata(key)?.toLongOrNull() ?: 0L
            durationMs = number(MediaMetadataRetriever.METADATA_KEY_DURATION)
            rotation = number(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION).toInt()
            metaWidth = number(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH).toInt()
            metaHeight = number(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT).toInt()
        } catch (e: RuntimeException) {
            // Se sigue con lo que diga MediaExtractor.
        } finally {
            runCatching { retriever.release() }
        }

        var videoMime: String? = null
        var audioMime: String? = null
        var audioFormat: MediaFormat? = null
        var width = 0
        var height = 0
        var fps = 0f
        var videoBitrate = 0
        var audioBitrate = 0
        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(path)
            var videoTrack = -1
            for (i in 0 until extractor.trackCount) {
                val f = extractor.getTrackFormat(i)
                val mime = f.getString(MediaFormat.KEY_MIME) ?: continue
                if (f.containsKey(MediaFormat.KEY_DURATION)) {
                    durationMs = maxOf(durationMs, f.getLong(MediaFormat.KEY_DURATION) / 1000)
                }
                if (mime.startsWith("video/") && videoMime == null) {
                    videoTrack = i
                    videoMime = mime
                    width = f.int(MediaFormat.KEY_WIDTH)
                    height = f.int(MediaFormat.KEY_HEIGHT)
                    videoBitrate = f.int(MediaFormat.KEY_BIT_RATE)
                    fps = runCatching { f.getInteger(MediaFormat.KEY_FRAME_RATE).toFloat() }
                        .recoverCatching { f.getFloat(MediaFormat.KEY_FRAME_RATE) }
                        .getOrDefault(0f)
                } else if (mime.startsWith("audio/") && audioMime == null) {
                    audioMime = mime
                    audioFormat = f
                    audioBitrate = f.int(MediaFormat.KEY_BIT_RATE)
                }
            }
            if (videoTrack >= 0) measureFps(extractor, videoTrack).let { if (it > 0f) fps = it }
        } catch (e: IOException) {
            throw IOException("No se pudo leer el video.", e)
        } catch (e: RuntimeException) {
            throw IOException("No se pudo leer el video.", e)
        } finally {
            extractor.release()
        }

        if (width <= 0) width = metaWidth
        if (height <= 0) height = metaHeight
        if (frag != null && fragmented) durationMs = maxOf(durationMs, frag.durationMs)
        if (videoMime != null && videoBitrate <= 0 && durationMs > 0) {
            val total = size * 8000 / durationMs
            val audio = if (audioMime == null) 0 else if (audioBitrate > 0) audioBitrate else 128_000
            videoBitrate = (total - audio).coerceIn(0L, Int.MAX_VALUE.toLong()).toInt()
        }

        val mime = audioMime
        return VideoProbe(
            path = path, sizeBytes = size, durationMs = durationMs,
            videoMime = videoMime, width = width, height = height, fps = fps, videoBitrate = videoBitrate,
            audioMime = mime,
            audioSupportedByPhone = audioFormat != null && mime != null && phoneDecodes(
                mime,
                audioFormat.int(MediaFormat.KEY_SAMPLE_RATE),
                audioFormat.int(MediaFormat.KEY_CHANNEL_COUNT)
            ),
            audioSupportedByFfmpeg = mime != null && ffmpegDecodes(mime),
            fragmented = fragmented,
            rotation = rotation,
            videoSamples = frag?.videoSamples ?: 0L
        )
    }

    private fun MediaFormat.int(key: String): Int =
        if (containsKey(key)) runCatching { getInteger(key) }.getOrDefault(0) else 0

    /** Cuadros por segundo reales a partir de las marcas de tiempo de las primeras muestras. */
    private fun measureFps(extractor: MediaExtractor, track: Int): Float {
        extractor.selectTrack(track)
        var n = 0
        var first = Long.MAX_VALUE
        var last = Long.MIN_VALUE
        while (n < 600 && extractor.sampleTrackIndex >= 0) {
            val t = extractor.sampleTime
            first = minOf(first, t)
            last = maxOf(last, t)
            n++
            if (!extractor.advance()) break
        }
        extractor.unselectTrack(track)
        return if (n >= 10 && last > first) ((n - 1) * 1_000_000.0 / (last - first)).toFloat() else 0f
    }

    private fun phoneDecodes(mime: String, sampleRate: Int, channels: Int): Boolean = runCatching {
        val format = MediaFormat.createAudioFormat(
            mime, if (sampleRate > 0) sampleRate else 48_000, if (channels > 0) channels else 2
        )
        MediaCodecList(MediaCodecList.REGULAR_CODECS).findDecoderForFormat(format) != null
    }.getOrDefault(false)

    @OptIn(markerClass = [UnstableApi::class])
    private fun ffmpegDecodes(mime: String): Boolean =
        runCatching { FfmpegLibrary.isAvailable() && FfmpegLibrary.supportsFormat(mime) }.getOrDefault(false)

    private fun hasHevcEncoder(): Boolean = MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.any { c ->
        c.isEncoder && c.supportedTypes.any { it.equals(MediaFormat.MIMETYPE_VIDEO_HEVC, ignoreCase = true) }
    }

    // ---------------------------------------------------------------- conversión

    @OptIn(markerClass = [UnstableApi::class])
    suspend fun convert(ctx: Context, src: String, dst: File, mode: ConvertMode, careful: Boolean = false, onProgress: (Float) -> Unit) {
        // Antes de cualquier borrado: el destino jamás puede ser el original.
        if (File(src).canonicalFile == dst.canonicalFile) {
            throw IOException("El destino no puede ser el mismo archivo original.")
        }
        var done = false
        try {
            val source = withContext(Dispatchers.IO) { probe(ctx, src) }
            if (mode == ConvertMode.HEVC && source.videoMime != null && !hasHevcEncoder()) {
                throw IOException("Este teléfono no tiene codificador HEVC; prueba H.264")
            }
            withContext(Dispatchers.Main) { export(ctx.applicationContext, source, dst, mode, careful, onProgress) }
            done = true
        } catch (e: CancellationException) {
            throw e
        } catch (e: IOException) {
            throw e
        } catch (e: ExportException) {
            throw exportError(e)
        } catch (e: Exception) {
            throw IOException("No se pudo convertir el video.", e)
        } finally {
            if (!done) dst.delete()
        }
    }

    @OptIn(markerClass = [UnstableApi::class])
    private fun exportError(e: ExportException) =
        EncoderException("No se pudo convertir el video (${e.errorCodeName}).", e)

    /**
     * Se llama en el hilo principal: Transformer exige crearlo y consultarlo en el mismo hilo.
     *
     * [careful]: más lento, para videos en que el codificador pierde cuadros o se traba. Le entrega pocos
     * cuadros a la vez, no le pide velocidad máxima y separa audio y video para que uno no detenga al otro
     * (https://github.com/androidx/media/issues/3357).
     */
    @OptIn(markerClass = [UnstableApi::class])
    private suspend fun export(
        ctx: Context, source: VideoProbe, dst: File, mode: ConvertMode, careful: Boolean, onProgress: (Float) -> Unit
    ) {
        val fix = mode == ConvertMode.FIX
        // En «Solo arreglar» el AAC pasa sin recodificar: pedir ajustes o filtros lo obligaría.
        val encodeAudio = !fix || source.audioMime != MimeTypes.AUDIO_AAC

        val encoders = DefaultEncoderFactory.Builder(ctx).setEnableFallback(true)
        if (encodeAudio) {
            encoders.setRequestedAudioEncoderSettings(
                AudioEncoderSettings.Builder().setBitrate(ConvertMath.AUDIO_BITRATE).build()
            )
        }
        if (!fix) {
            // Pedir un bitrate también obliga a recodificar aunque el origen ya sea del mismo códec.
            encoders.setRequestedVideoEncoderSettings(
                VideoEncoderSettings.Builder()
                    .setBitrate(
                        ConvertMath.targetVideoBitrate(
                            mode, source.width, source.height, source.fps, source.videoBitrate
                        )
                    )
                    .apply { if (careful) setEncoderPerformanceParameters(VideoEncoderSettings.RATE_UNSET, VideoEncoderSettings.RATE_UNSET) }
                    .build()
            )
        }

        val builder = Transformer.Builder(ctx)
            .setAssetLoaderFactory(DefaultAssetLoaderFactory(ctx, AudioFallbackDecoderFactory(ctx), Clock.DEFAULT))
            .setEncoderFactory(encoders.build())
            .setAudioMimeType(MimeTypes.AUDIO_AAC)
            // Sin avance en este tiempo: ERROR_CODE_MUXING_TIMEOUT y se pasa al siguiente intento.
            .setMaxDelayBetweenMuxerSamplesMs(30_000)
        if (careful) builder.experimentalSetMaxFramesInEncoder(4)
        if (!fix) {
            builder.setVideoMimeType(if (mode == ConvertMode.HEVC) MimeTypes.VIDEO_H265 else MimeTypes.VIDEO_H264)
        }
        val transformer = builder.build()

        val result = CompletableDeferred<ExportResult>()
        transformer.addListener(object : Transformer.Listener {
            override fun onCompleted(composition: Composition, exportResult: ExportResult) {
                result.complete(exportResult)
            }

            override fun onError(
                composition: Composition, exportResult: ExportResult, exportException: ExportException
            ) {
                result.completeExceptionally(exportException)
            }
        })

        fun item() = EditedMediaItem.Builder(MediaItem.fromUri(Uri.fromFile(File(source.path)))).apply {
            if (encodeAudio) setEffects(Effects(listOf<AudioProcessor>(stereoDownmix()), emptyList()))
        }
        val composition = if (careful && source.videoMime != null && source.audioMime != null) Composition.Builder(
            EditedMediaItemSequence.Builder(item().setRemoveAudio(true).build()).build(),
            EditedMediaItemSequence.Builder(item().setRemoveVideo(true).build()).build()
        ) else Composition.Builder(EditedMediaItemSequence.Builder(item().build()).build())
        // HDR → SDR de 8 bits (en videos SDR no cambia nada).
        if (!fix) composition.setHdrMode(Composition.HDR_MODE_TONE_MAP_HDR_TO_SDR_USING_OPEN_GL)

        try {
            transformer.start(composition.build(), dst.absolutePath)
            val holder = ProgressHolder()
            while (!result.isCompleted) {
                if (transformer.getProgress(holder) == Transformer.PROGRESS_STATE_AVAILABLE) {
                    onProgress(holder.progress / 100f)
                }
                withTimeoutOrNull(300) { result.join() }
            }
            result.await()
            onProgress(1f)
        } finally {
            // Cancelado o fallido: detener los códecs antes de que se borre el destino.
            if (!result.isCompleted) transformer.cancel()
        }
    }

    /** Mono y estéreo quedan igual; 3 canales o más bajan a estéreo. */
    @OptIn(markerClass = [UnstableApi::class])
    private fun stereoDownmix(): ChannelMixingAudioProcessor {
        val mixer = ChannelMixingAudioProcessor()
        mixer.putChannelMixingMatrix(ChannelMixingMatrix.create(1, 1))
        mixer.putChannelMixingMatrix(ChannelMixingMatrix.create(2, 2))
        // Por canal de entrada: (aporte a la izquierda, aporte a la derecha). No se usa
        // createForConstantPower: en 1.6.1 sus tablas de 3+ canales quedan cruzadas.
        val c = 0.7071f
        val fl = floatArrayOf(1f, 0f)
        val fr = floatArrayOf(0f, 1f)
        val fc = floatArrayOf(c, c)
        val lfe = floatArrayOf(0.5f, 0.5f)
        val bc = floatArrayOf(0.5f, 0.5f)
        val bl = floatArrayOf(c, 0f) // también lateral izquierdo
        val br = floatArrayOf(0f, c)
        listOf(
            listOf(fl, fr, fc),
            listOf(fl, fr, bl, br),
            listOf(fl, fr, fc, bl, br),
            listOf(fl, fr, fc, lfe, bl, br), // 5.1
            listOf(fl, fr, fc, lfe, bc, bl, br), // 6.1
            listOf(fl, fr, fc, lfe, bl, br, bl, br) // 7.1
        ).forEach { layout ->
            val coefficients = FloatArray(layout.size * 2) { layout[it / 2][it % 2] }
            // Atenuado para que los pasajes fuertes no saturen al sumar canales.
            mixer.putChannelMixingMatrix(ChannelMixingMatrix(layout.size, 2, coefficients).scaleBy(0.7f))
        }
        return mixer
    }

    /** FFmpeg para el audio que el teléfono no decodifica; todo lo demás, el decodificador normal. */
    @OptIn(markerClass = [UnstableApi::class])
    private class AudioFallbackDecoderFactory(ctx: Context) : Codec.DecoderFactory {
        private val phone = DefaultDecoderFactory.Builder(ctx).setEnableDecoderFallback(true).build()

        override fun createForAudioDecoding(format: Format): Codec {
            val mime = format.sampleMimeType
            val ffmpeg = mime != null && ffmpegDecodes(mime)
            if (ffmpeg && !phoneDecodes(mime!!, format.sampleRate, format.channelCount)) {
                return createFfmpegAudioCodec(format)
            }
            return try {
                phone.createForAudioDecoding(format)
            } catch (e: ExportException) {
                if (ffmpeg) createFfmpegAudioCodec(format) else throw e
            }
        }

        override fun createForVideoDecoding(
            format: Format, outputSurface: Surface, requestSdrToneMapping: Boolean
        ): Codec = phone.createForVideoDecoding(format, outputSurface, requestSdrToneMapping)
    }

    // ---------------------------------------------------------------- verificación

    /** [exact]: no se acepta ni un cuadro de diferencia. */
    fun verify(ctx: Context, src: VideoProbe, dst: File, exact: Boolean = false, onProgress: (Float) -> Unit = {}): String? {
        if (!dst.isFile || dst.length() <= 0) return "No se creó el archivo convertido."
        return try {
            verifyContents(src, dst, exact, onProgress)
        } catch (e: IOException) {
            "No se pudo leer el video convertido."
        } catch (e: RuntimeException) {
            "No se pudo leer el video convertido."
        }
    }

    private fun verifyContents(src: VideoProbe, dst: File, exact: Boolean, onProgress: (Float) -> Unit): String? {
        val out = tracks(dst.absolutePath)
        if (src.videoMime != null && out.video < 0) return "Falta la pista de video."
        if (src.audioMime != null && out.audio < 0) return "Falta la pista de audio."
        if (src.audioMime == null && out.audio >= 0) return "Apareció una pista de audio que el original no tenía."
        if (out.audio >= 0 && out.audioMime != MediaFormat.MIMETYPE_AUDIO_AAC) return "El audio no quedó en AAC."
        // El codificador puede bajar la resolución por su cuenta: eso no se acepta.
        val shortSide = minOf(src.width, src.height)
        if (out.video >= 0 && shortSide > 0 && out.shortSide > 0 && out.shortSide < shortSide * 0.95) {
            return "El video convertido perdió resolución."
        }

        var durationMs = 0L
        val retriever = MediaMetadataRetriever()
        try {
            retriever.setDataSource(dst.absolutePath)
            durationMs = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 0L
            if (durationMs <= 0) return "El video convertido no tiene duración."
            if (src.durationMs > 0 && abs(durationMs - src.durationMs) > maxOf(1500L, src.durationMs / 100)) {
                return "La duración no coincide con la del original."
            }
            if (out.video >= 0) {
                val frame = retriever.getFrameAtTime(durationMs * 500, MediaMetadataRetriever.OPTION_CLOSEST_SYNC)
                    ?: return "No se pudo mostrar un cuadro del video convertido."
                frame.recycle()
            }
        } finally {
            runCatching { retriever.release() }
        }

        if (src.videoMime != null) {
            // En un fMP4, MediaExtractor puede leer solo el primer fragmento: vale la cuenta exacta de FragMp4.
            // (Duración × cps no sirve: el audio puede durar más que el video.)
            val share = if (src.fragmented) 1f else 0.5f
            val frames = countSamples(dst.absolutePath, durationMs) { onProgress(it * share) }
            val original = if (src.fragmented) src.videoSamples
            else countSamples(src.path, src.durationMs) { onProgress(0.5f + it * 0.5f) }
            if (abs(frames - original) > if (exact) 0 else original / 100 + 2) {
                return "Faltan cuadros de video ($frames de $original)."
            }
        }

        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(dst.absolutePath)
            extractor.selectTrack(if (out.video >= 0) out.video else out.audio)
            for (percent in intArrayOf(25, 50, 90)) {
                val target = durationMs * 10 * percent
                extractor.seekTo(target, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)
                val time = extractor.sampleTime
                if (time < 0 || time < target - 20_000_000 || time > target + 1_000_000) {
                    return "No se puede adelantar el video convertido al $percent %."
                }
            }
        } finally {
            extractor.release()
        }
        onProgress(1f)
        return null
    }

    private class Tracks(val video: Int, val audio: Int, val audioMime: String?, val shortSide: Int)

    private fun tracks(path: String): Tracks {
        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(path)
            var video = -1
            var audio = -1
            var audioMime: String? = null
            var shortSide = 0
            for (i in 0 until extractor.trackCount) {
                val f = extractor.getTrackFormat(i)
                val mime = f.getString(MediaFormat.KEY_MIME) ?: continue
                if (mime.startsWith("video/") && video < 0) {
                    video = i
                    shortSide = minOf(f.int(MediaFormat.KEY_WIDTH), f.int(MediaFormat.KEY_HEIGHT))
                } else if (mime.startsWith("audio/") && audio < 0) {
                    audio = i
                    audioMime = mime
                }
            }
            return Tracks(video, audio, audioMime, shortSide)
        } finally {
            extractor.release()
        }
    }

    /** Recorre la primera pista de video y cuenta sus muestras. */
    private fun countSamples(path: String, durationMs: Long, onProgress: (Float) -> Unit): Long {
        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(path)
            val track = (0 until extractor.trackCount).firstOrNull {
                extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME)?.startsWith("video/") == true
            } ?: return 0
            extractor.selectTrack(track)
            var n = 0L
            while (extractor.sampleTrackIndex >= 0) {
                n++
                if (n % 300 == 0L && durationMs > 0) {
                    onProgress((extractor.sampleTime / 1000f / durationMs).coerceIn(0f, 1f))
                }
                if (!extractor.advance()) break
            }
            onProgress(1f)
            return n
        } finally {
            extractor.release()
        }
    }
}
