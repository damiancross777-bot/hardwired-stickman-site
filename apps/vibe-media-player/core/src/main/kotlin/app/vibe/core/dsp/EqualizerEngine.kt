package app.vibe.core.dsp

import java.nio.ByteBuffer
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/**
 * Real-time 10-band graphic equaliser with preamp, bass/treble shelves and a safety limiter.
 * Not thread-safe for [process]; [update] may be called from another thread (it only swaps a snapshot).
 */
class EqualizerEngine(val sampleRate: Int, val channels: Int) {
    private class Section(val coeffs: Coeffs) { val perChannel = Array(0) { Biquad() } }

    @Volatile private var pending: EqSettings? = EqSettings()
    private var applied: EqSettings = EqSettings(enabled = false)

    private var filters: Array<Array<Biquad>> = emptyArray()   // [section][channel]
    private var bypass = true
    private var targetGain = 1.0
    private var currentGain = 1.0
    private var limiterOn = true
    private var limiterGr = 1.0
    private val releaseCoef = 1.0 - kotlin.math.exp(-1.0 / (0.12 * sampleRate))   // ~120 ms release

    fun update(settings: EqSettings) { pending = settings.coerced() }

    private fun applyPending() {
        val s = pending ?: return
        pending = null
        applied = s
        bypass = s.isNeutral
        limiterOn = s.limiter
        if (bypass) { filters = emptyArray(); targetGain = 1.0; return }
        val sr = sampleRate.toDouble()
        val list = ArrayList<Coeffs>()
        if (s.bassBoostDb != 0f) list += BiquadDesign.design(FilterType.LOW_SHELF, sr, EqBands.BASS_SHELF_HZ, s.bassBoostDb.toDouble(), 0.707)
        for (i in 0 until EqBands.COUNT) {
            val fc = EqBands.FREQUENCIES_HZ[i].toDouble()
            if (s.bands[i] != 0f && fc < sr * 0.45) {
                list += BiquadDesign.design(FilterType.PEAKING, sr, fc, s.bands[i].toDouble(), EqBands.Q_OCTAVE)
            }
        }
        if (s.trebleDb != 0f) list += BiquadDesign.design(FilterType.HIGH_SHELF, sr, EqBands.TREBLE_SHELF_HZ, s.trebleDb.toDouble(), 0.707)
        filters = Array(list.size) { idx -> Array(channels) { Biquad().also { b -> b.set(list[idx]) } } }
        targetGain = 10.0.pow(s.effectivePreampDb(sr) / 20.0)
    }

    /** Process interleaved float samples in place. [frames] is the number of sample frames. */
    fun process(buf: FloatArray, offset: Int, frames: Int) {
        if (pending != null) applyPending()
        if (bypass) return
        val ch = channels
        val step = if (frames > 0) (targetGain - currentGain) / frames else 0.0
        var idx = offset
        for (n in 0 until frames) {
            currentGain += step
            var peak = 0.0
            for (c in 0 until ch) {
                var x = buf[idx + c].toDouble() * currentGain
                for (section in filters) x = section[c].process(x)
                buf[idx + c] = x.toFloat()
                peak = max(peak, abs(x))
            }
            if (limiterOn) {
                val need = if (peak > LIMIT) LIMIT / peak else 1.0
                limiterGr = if (need < limiterGr) need else limiterGr + (1.0 - limiterGr) * releaseCoef
                if (limiterGr < 1.0) for (c in 0 until ch) buf[idx + c] = (buf[idx + c] * limiterGr).toFloat()
            }
            for (c in 0 until ch) buf[idx + c] = min(1f, max(-1f, buf[idx + c]))
            idx += ch
        }
        currentGain = targetGain
    }

    /** 16-bit little-endian PCM, as ExoPlayer hands it to an AudioProcessor. */
    fun processS16(input: ByteBuffer, output: ByteBuffer) {
        val n = input.remaining() / 2
        if (pending != null) applyPending()
        if (bypass) { output.put(input); return }
        val tmp = FloatArray(n)
        val sb = input.asShortBuffer()
        for (i in 0 until n) tmp[i] = sb.get(i) / 32768f
        input.position(input.limit())
        process(tmp, 0, n / channels)
        for (i in 0 until n) {
            val v = Math.round(tmp[i] * 32767f).coerceIn(-32768, 32767)
            output.putShort(v.toShort())
        }
    }

    /** 32-bit float PCM. */
    fun processF32(input: ByteBuffer, output: ByteBuffer) {
        val n = input.remaining() / 4
        if (pending != null) applyPending()
        if (bypass) { output.put(input); return }
        val tmp = FloatArray(n)
        input.asFloatBuffer().get(tmp)
        input.position(input.limit())
        process(tmp, 0, n / channels)
        for (i in 0 until n) output.putFloat(tmp[i])
    }

    private companion object { const val LIMIT = 0.98 }
}
