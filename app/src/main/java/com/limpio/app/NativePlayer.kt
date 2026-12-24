package com.limpio.app

import android.app.PictureInPictureParams
import android.content.pm.ActivityInfo
import android.media.MediaPlayer
import android.net.Uri
import android.util.Rational
import android.view.Gravity
import android.widget.FrameLayout
import android.widget.VideoView
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Forward10
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PictureInPictureAlt
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Repeat
import androidx.compose.material.icons.filled.Replay10
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.app.PictureInPictureModeChangedInfo
import androidx.core.util.Consumer
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.io.File

/** Ninguno de los dos reproductores pudo con el video. */
@Composable
fun CannotPlayDialog(path: String, onClose: () -> Unit) {
    val ctx = LocalContext.current
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("No se puede reproducir") },
        text = { Text("Ni el reproductor de Android ni el de Archivos pudieron abrir ${File(path).name}. Puede estar dañado o tener un formato que tu teléfono no admite.") },
        confirmButton = { TextButton(onClick = { onClose(); FileOps.openWith(ctx, path) }) { Text("Abrir con otra app") } },
        dismissButton = { TextButton(onClick = onClose) { Text("Cerrar") } }
    )
}

/**
 * Reproductor de Android (VideoView) dentro de la app. Atiende un video a la vez: pasar a otro es una
 * petición nueva. Si falla la imagen o el sonido, el video pasa solo al reproductor de Archivos.
 */
@Composable
fun NativePlayerScreen(req: VideoRequest, onClose: () -> Unit) {
    val ctx = LocalContext.current
    val view = LocalView.current
    val activity = remember { ctx.findActivity() }
    val path = req.paths.getOrNull(req.index) ?: return
    val video = remember { VideoView(ctx) }
    var mp by remember { mutableStateOf<MediaPlayer?>(null) }
    // Al volver a la app, Android abre el video de nuevo: se sigue desde aquí y solo si estaba andando.
    var position by remember { mutableLongStateOf(VideoPositions.get(ctx, path)) }
    var wantPlay by remember { mutableStateOf(true) }
    var duration by remember { mutableLongStateOf(0L) }
    var playing by remember { mutableStateOf(false) }
    var ended by remember { mutableStateOf(false) }
    var seeking by remember { mutableStateOf<Float?>(null) }
    var controls by remember { mutableStateOf(true) }
    var speed by remember { mutableFloatStateOf(1f) }
    var speedMenu by remember { mutableStateOf(false) }
    var engineMenu by remember { mutableStateOf(false) }
    var loop by remember { mutableStateOf(false) }
    var inPip by remember { mutableStateOf(false) }
    var cannotPlay by remember { mutableStateOf(false) }

    fun save() = VideoPositions.save(ctx, path, position, duration)
    fun seek(to: Long) {
        position = to.coerceIn(0L, if (duration > 0) duration else Long.MAX_VALUE)
        ended = false
        runCatching { mp?.seekTo(position, MediaPlayer.SEEK_CLOSEST) }
    }
    fun play() {
        if (ended) seek(0)
        wantPlay = true
        video.start()
    }
    fun pause() { wantPlay = false; video.pause() }
    fun goTo(i: Int) {
        save()
        Playback.video = VideoRequest(req.paths, i, req.source)
    }
    fun toArchivos(failed: String?) {
        save()
        Playback.video = req.copy(native = false, failed = failed)
    }
    fun applySpeed() {
        val p = mp ?: return
        // Cambiar la velocidad en pausa lo pone a andar: se regresa a pausa.
        runCatching { p.playbackParams = p.playbackParams.setSpeed(speed); if (!wantPlay) video.pause() }
    }

    DisposableEffect(Unit) {
        fun failed() { if (req.failed == path) cannotPlay = true else toArchivos(path) }
        video.setOnPreparedListener { p ->
            mp = p
            if (p.duration > 0) duration = p.duration.toLong()
            p.isLooping = loop
            if (position > 0) runCatching { p.seekTo(position, MediaPlayer.SEEK_CLOSEST) }
            if (speed != 1f) applySpeed()
            if (wantPlay) video.start()
            if (p.videoWidth > 0) activity?.requestedOrientation =
                if (p.videoWidth > p.videoHeight) ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE else ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
        video.setOnErrorListener { _, _, _ -> mp = null; failed(); true }
        video.setOnInfoListener { _, what, _ ->
            // Android sigue sin sonido o sin imagen en vez de fallar: aquí cuenta como fallo.
            val half = what == MediaPlayer.MEDIA_INFO_AUDIO_NOT_PLAYING || what == MediaPlayer.MEDIA_INFO_VIDEO_NOT_PLAYING
            if (half && req.failed != path) toArchivos(path)
            half
        }
        video.setOnCompletionListener {
            VideoPositions.save(ctx, path, 0, 0)
            position = 0; wantPlay = false; ended = true; controls = true
        }
        video.setVideoURI(Uri.fromFile(File(path)))
        Playback.stopNow = { video.stopPlayback() }
        val window = activity?.window
        val insets = window?.let { WindowCompat.getInsetsController(it, view) }
        insets?.hide(WindowInsetsCompat.Type.systemBars())
        insets?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        view.keepScreenOn = true
        val pip = Consumer<PictureInPictureModeChangedInfo> { inPip = it.isInPictureInPictureMode }
        (activity as? ComponentActivity)?.addOnPictureInPictureModeChangedListener(pip)
        onDispose {
            Playback.stopNow = null
            if (!ended) save()
            mp = null
            video.stopPlayback()
            (activity as? ComponentActivity)?.removeOnPictureInPictureModeChangedListener(pip)
            insets?.show(WindowInsetsCompat.Type.systemBars())
            view.keepScreenOn = false
            activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }
    LaunchedEffect(Unit) {
        var n = 0
        while (true) {
            playing = video.isPlaying
            if (playing) {
                position = video.currentPosition.toLong()
                if (++n % 20 == 0) save()
            }
            delay(250)
        }
    }
    // Los videos sin índice no dicen cuánto duran: se lee aparte.
    LaunchedEffect(Unit) {
        val ms = withContext(Dispatchers.IO) { VideoRepair.durationMs(path) }
        if (duration <= 0) duration = ms
    }
    LaunchedEffect(ended) {
        if (!ended) return@LaunchedEffect
        if (req.index >= req.paths.lastIndex) onClose()
        else if (PlayPrefs.videoAutoplay) { delay(PlayPrefs.videoWait * 1000L); goTo(req.index + 1) }
    }
    LaunchedEffect(controls, playing, seeking, speedMenu, engineMenu) {
        if (controls && playing && seeking == null && !speedMenu && !engineMenu) { delay(3500); controls = false }
    }
    BackHandler { onClose() }
    if (cannotPlay) CannotPlayDialog(path, onClose)

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AndroidView(
            factory = { c ->
                FrameLayout(c).apply {
                    addView(video, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT, Gravity.CENTER))
                }
            },
            modifier = Modifier.fillMaxSize()
        )
        Box(Modifier.fillMaxSize().pointerInput(Unit) {
            detectTapGestures(
                onTap = { controls = !controls },
                onDoubleTap = { o -> seek(position + if (o.x < size.width / 2) -10_000 else 10_000) }
            )
        })
        if (controls && !inPip) Box(Modifier.fillMaxSize().systemBarsPadding().padding(12.dp)) {
            Row(
                Modifier.fillMaxWidth().align(Alignment.TopCenter).clip(RoundedCornerShape(18.dp)).background(Color(0x73000000)).padding(horizontal = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                IconButton(onClick = onClose) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Cerrar", tint = Color.White) }
                Text(File(path).name, color = Color.White, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f), fontWeight = FontWeight.SemiBold)
                Box {
                    TextButton(onClick = { engineMenu = true }) { Text("Android ▾", color = Color(0xFF8CF0C8)) }
                    DropdownMenu(expanded = engineMenu, onDismissRequest = { engineMenu = false }) {
                        DropdownMenuItem(
                            text = { Text("Usar el reproductor de Archivos (subtítulos, cola, gestos)") },
                            onClick = { engineMenu = false; PlayPrefs.videoNative = false; PlayPrefs.save(); toArchivos(null) }
                        )
                        DropdownMenuItem(text = { Text("Abrir con otra app…") }, onClick = { engineMenu = false; pause(); FileOps.openWith(ctx, path) })
                    }
                }
                Box {
                    TextButton(onClick = { speedMenu = true }) { Text("${speed}×", color = Color.White) }
                    DropdownMenu(expanded = speedMenu, onDismissRequest = { speedMenu = false }) {
                        listOf(0.5f, 0.75f, 1f, 1.25f, 1.5f, 2f).forEach { s ->
                            DropdownMenuItem(text = { Text("${s}×") }, onClick = { speedMenu = false; speed = s; applySpeed() })
                        }
                    }
                }
                IconButton(onClick = { loop = !loop; runCatching { mp?.isLooping = loop } }) {
                    Icon(Icons.Filled.Repeat, "Repetir", tint = if (loop) Color(0xFF8CF0C8) else Color.White)
                }
                IconButton(onClick = {
                    val w = video.width; val h = video.height
                    val r = if (w > 0 && h > 0) w.toFloat() / h else 16f / 9
                    val shape = if (r > 2.39f) Rational(239, 100) else if (r < 0.42f) Rational(100, 239) else Rational((r * 1000).toInt(), 1000)
                    runCatching { activity?.enterPictureInPictureMode(PictureInPictureParams.Builder().setAspectRatio(shape).build()) }
                }) { Icon(Icons.Filled.PictureInPictureAlt, "Ventana flotante", tint = Color.White) }
            }
            Row(Modifier.align(Alignment.Center), horizontalArrangement = Arrangement.spacedBy(20.dp), verticalAlignment = Alignment.CenterVertically) {
                if (req.paths.size > 1) RoundBtn(Icons.Filled.SkipPrevious, "Anterior", 52) { if (position > 3000 || req.index == 0) seek(0) else goTo(req.index - 1) }
                RoundBtn(Icons.Filled.Replay10, "Retroceder 10 segundos", 56) { seek(position - 10_000) }
                RoundBtn(if (playing) Icons.Filled.Pause else Icons.Filled.PlayArrow, if (playing) "Pausar" else "Reproducir", 72) { if (playing) pause() else play() }
                RoundBtn(Icons.Filled.Forward10, "Adelantar 10 segundos", 56) { seek(position + 10_000) }
                if (req.index < req.paths.lastIndex) RoundBtn(Icons.Filled.SkipNext, "Siguiente", 52) { goTo(req.index + 1) }
            }
            Row(
                Modifier.fillMaxWidth().align(Alignment.BottomCenter).clip(RoundedCornerShape(18.dp)).background(Color(0x73000000)).padding(horizontal = 14.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically
            ) {
                val total = duration.coerceAtLeast(1L).toFloat()
                Text(MediaUtil.fmtTime(seeking?.toLong() ?: position), color = Color.White)
                Slider(
                    value = (seeking ?: position.toFloat()).coerceIn(0f, total), valueRange = 0f..total,
                    onValueChange = { seeking = it },
                    onValueChangeFinished = { seeking?.let { seek(it.toLong()) }; seeking = null },
                    modifier = Modifier.weight(1f)
                )
                Text(MediaUtil.fmtTime(duration), color = Color.White)
            }
        }
    }
}
