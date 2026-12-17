package app.vibe.core.dsp

import kotlinx.serialization.Serializable
import kotlin.math.max

object EqBands {
    /** Octave-spaced ISO centre frequencies. */
    val FREQUENCIES_HZ: List<Int> = listOf(31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
    val LABELS: List<String> = listOf("31", "62", "125", "250", "500", "1K", "2K", "4K", "8K", "16K")
    const val COUNT = 10
    const val MAX_DB = 12f
    const val MIN_DB = -12f
    const val PREAMP_MAX_DB = 15f
    const val Q_OCTAVE = 1.41
    const val BASS_SHELF_HZ = 90.0
    const val TREBLE_SHELF_HZ = 10000.0
}

/**
 * Everything the equaliser needs. Immutable; the UI keeps one of these and sends it to the engine.
 * @param bassBoostDb extra low shelf at 90 Hz (the quick "bass boost" knob)
 * @param trebleDb extra high shelf at 10 kHz
 * @param autoPreamp lowers the preamp by the curve's loudest boost so boosts do not clip
 */
@Serializable
data class EqSettings(
    val enabled: Boolean = true,
    val preampDb: Float = 0f,
    val bands: List<Float> = List(EqBands.COUNT) { 0f },
    val bassBoostDb: Float = 0f,
    val trebleDb: Float = 0f,
    val autoPreamp: Boolean = true,
    val limiter: Boolean = true,
) {
    init { require(bands.size == EqBands.COUNT) { "EQ needs exactly ${EqBands.COUNT} bands" } }

    fun withBand(index: Int, gainDb: Float): EqSettings =
        copy(bands = bands.toMutableList().also { it[index] = gainDb.coerceIn(EqBands.MIN_DB, EqBands.MAX_DB) })

    /** Clamp every value into its legal range (used when loading saved or imported data). */
    fun coerced(): EqSettings = copy(
        preampDb = preampDb.coerceIn(-EqBands.PREAMP_MAX_DB, EqBands.PREAMP_MAX_DB),
        bands = bands.map { it.coerceIn(EqBands.MIN_DB, EqBands.MAX_DB) },
        bassBoostDb = bassBoostDb.coerceIn(0f, EqBands.MAX_DB),
        trebleDb = trebleDb.coerceIn(EqBands.MIN_DB, EqBands.MAX_DB),
    )

    /** True when the engine would pass audio through untouched. */
    val isNeutral: Boolean
        get() = !enabled || (preampDb == 0f && bassBoostDb == 0f && trebleDb == 0f && bands.all { it == 0f })

    /** Loudest positive gain of the combined curve, in dB (>= 0). */
    fun peakBoostDb(sampleRate: Double = 48000.0): Double {
        val shelf = shelfCoeffs(sampleRate)
        var peak = 0.0
        var f = 20.0
        while (f <= 20000.0) {
            peak = max(peak, curveDb(f, sampleRate, shelf))
            f *= 1.06
        }
        return peak
    }

    /** Preamp actually applied: the user's value, minus the headroom needed when [autoPreamp] is on. */
    fun effectivePreampDb(sampleRate: Double = 48000.0): Double =
        preampDb - if (autoPreamp) peakBoostDb(sampleRate) else 0.0

    /** Combined magnitude response (excluding preamp) at [freqHz]. */
    fun responseDb(freqHz: Double, sampleRate: Double = 48000.0): Double =
        curveDb(freqHz, sampleRate, shelfCoeffs(sampleRate))

    private fun shelfCoeffs(sr: Double): Pair<Coeffs, Coeffs> = Pair(
        BiquadDesign.design(FilterType.LOW_SHELF, sr, EqBands.BASS_SHELF_HZ, bassBoostDb.toDouble(), 0.707),
        BiquadDesign.design(FilterType.HIGH_SHELF, sr, EqBands.TREBLE_SHELF_HZ, trebleDb.toDouble(), 0.707),
    )

    private fun curveDb(f: Double, sr: Double, shelf: Pair<Coeffs, Coeffs>): Double {
        var db = BiquadDesign.magnitudeDb(shelf.first, sr, f) + BiquadDesign.magnitudeDb(shelf.second, sr, f)
        for (i in 0 until EqBands.COUNT) {
            val fc = EqBands.FREQUENCIES_HZ[i].toDouble()
            if (fc >= sr * 0.45 || bands[i] == 0f) continue
            db += BiquadDesign.magnitudeDb(
                BiquadDesign.design(FilterType.PEAKING, sr, fc, bands[i].toDouble(), EqBands.Q_OCTAVE), sr, f,
            )
        }
        return db
    }
}
