/*
 * Puente hacia FfmpegAudioDecoder (es package-private, por eso este archivo vive en su mismo paquete).
 * Lo adapta a la interfaz Codec de Transformer para poder convertir AC-3, E-AC-3, DTS, TrueHD…
 */
package androidx.media3.decoder.ffmpeg

import android.media.MediaCodec
import android.view.Surface
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.decoder.DecoderInputBuffer
import androidx.media3.decoder.SimpleDecoderOutputBuffer
import androidx.media3.transformer.Codec
import androidx.media3.transformer.ExportException
import java.nio.ByteBuffer

private const val BUFFERS = 16

/** Holgado: los buffers de entrada del exportador no pueden crecer (TrueHD/DTS-HD traen cuadros grandes). */
private const val MIN_INPUT_BYTES = 512 * 1024

/** Decodificador de audio FFmpeg (salida PCM de 16 bits) usable por Transformer. */
@OptIn(markerClass = [UnstableApi::class])
fun createFfmpegAudioCodec(format: Format): Codec = try {
    val size = maxOf(format.maxInputSize, MIN_INPUT_BYTES)
    FfmpegAudioCodec(format, FfmpegAudioDecoder(format, BUFFERS, BUFFERS, size, false))
} catch (e: FfmpegDecoderException) {
    throw ffmpegError(e, ExportException.ERROR_CODE_DECODER_INIT_FAILED, format)
} catch (e: RuntimeException) {
    throw ffmpegError(e, ExportException.ERROR_CODE_DECODER_INIT_FAILED, format)
}

@OptIn(markerClass = [UnstableApi::class])
private fun ffmpegError(cause: Throwable, code: Int, format: Format): ExportException =
    ExportException.createForCodec(
        cause, code, ExportException.CodecInfo(format.toString(), false, true, "ffmpeg")
    )

@OptIn(markerClass = [UnstableApi::class])
private class FfmpegAudioCodec(
    private val inputFormat: Format,
    private val decoder: FfmpegAudioDecoder
) : Codec {
    private var input: DecoderInputBuffer? = null
    private var output: SimpleDecoderOutputBuffer? = null
    private val info = MediaCodec.BufferInfo()
    private var outputFormat: Format? = null
    private var inputEnded = false
    private var outputEnded = false

    override fun getConfigurationFormat(): Format = inputFormat
    override fun getName(): String = decoder.name
    override fun getInputFormat(): Format = inputFormat
    override fun getInputSurface(): Surface = throw UnsupportedOperationException()
    override fun signalEndOfInputStream(): Unit = throw UnsupportedOperationException()

    override fun maybeDequeueInputBuffer(inputBuffer: DecoderInputBuffer): Boolean {
        if (inputEnded) return false
        if (input == null) {
            val free = guard { decoder.dequeueInputBuffer() } ?: return false
            input = free
            inputBuffer.data = free.data
            inputBuffer.clear()
        }
        return true
    }

    override fun queueInputBuffer(inputBuffer: DecoderInputBuffer) {
        val target = checkNotNull(input)
        if (inputBuffer.isEndOfStream) {
            inputEnded = true
            target.addFlag(C.BUFFER_FLAG_END_OF_STREAM)
        } else {
            // data ya es el mismo ByteBuffer del decodificador, con posición y límite puestos.
            target.timeUs = inputBuffer.timeUs
        }
        guard { decoder.queueInputBuffer(target) }
        input = null
        inputBuffer.data = null
    }

    /** Deja en [output] el siguiente bloque de PCM, si ya está listo. */
    private fun pull(): SimpleDecoderOutputBuffer? {
        output?.let { return it }
        if (outputEnded) return null
        val next = guard { decoder.dequeueOutputBuffer() } ?: return null
        if (next.isEndOfStream) {
            outputEnded = true
            next.release()
            return null
        }
        val data = next.data
        if (data == null || !data.hasRemaining()) {
            next.release()
            return null
        }
        info.set(0, data.remaining(), next.timeUs, 0)
        output = next
        return next
    }

    override fun getOutputFormat(): Format? {
        outputFormat?.let { return it }
        val ready = pull() != null
        // Si la pista no produjo nada, se informa el formato de entrada para que la exportación termine.
        if (!ready && !outputEnded) return null
        val channels = if (ready) decoder.channelCount else maxOf(inputFormat.channelCount, 1)
        val rate = when {
            ready -> decoder.sampleRate
            inputFormat.sampleRate > 0 -> inputFormat.sampleRate
            else -> 48_000
        }
        return Format.Builder()
            .setSampleMimeType(MimeTypes.AUDIO_RAW)
            .setChannelCount(channels)
            .setSampleRate(rate)
            .setPcmEncoding(C.ENCODING_PCM_16BIT)
            .build()
            .also { outputFormat = it }
    }

    override fun getOutputBuffer(): ByteBuffer? = pull()?.data

    override fun getOutputBufferInfo(): MediaCodec.BufferInfo? = if (pull() != null) info else null

    override fun releaseOutputBuffer(render: Boolean) {
        output?.release()
        output = null
    }

    override fun releaseOutputBuffer(renderPresentationTimeUs: Long): Unit =
        throw UnsupportedOperationException()

    override fun isEnded(): Boolean = outputEnded && output == null

    override fun release() {
        input = null
        output = null
        decoder.release()
    }

    private inline fun <T> guard(block: () -> T): T = try {
        block()
    } catch (e: FfmpegDecoderException) {
        throw ffmpegError(e, ExportException.ERROR_CODE_DECODING_FAILED, inputFormat)
    }
}
