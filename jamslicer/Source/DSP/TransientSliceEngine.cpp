#include "DSP/TransientSliceEngine.h"

#include <cmath>
#include <vector>

namespace jamslicer
{

namespace
{
    constexpr float hfWeight        = 2.0f;     // +6 dB emphasis on high-frequency energy
    constexpr double hfCutoffHz     = 2000.0;   // one-pole high-pass for the HF detector
    constexpr double attackMs       = 1.0;
    constexpr double releaseMs      = 50.0;
    constexpr double tailPadMs      = 5.0;      // kept after the last sample above the floor
    constexpr double zeroCrossMs    = 3.0;      // search window for zero-crossing snapping
    constexpr double fadeInMs       = 2.0;
    constexpr double fadeOutMs      = 5.0;
    constexpr double minHysteresisDb = 3.0;     // floor is always at least this far below threshold

    float coefForMs (double ms, double sr) noexcept
    {
        return (float) std::exp (-1.0 / (ms * 0.001 * sr));
    }

    float dbToGain (float db) noexcept   { return std::pow (10.0f, db / 20.0f); }

    /** Nearest sign change of the channel-summed signal to `pos`, within +-radius. */
    int nearestZeroCrossing (const juce::AudioBuffer<float>& buf, int pos, int radius)
    {
        const auto numSamples = buf.getNumSamples();
        const auto numChans   = buf.getNumChannels();

        auto monoAt = [&] (int i)
        {
            float s = 0.0f;
            for (int ch = 0; ch < numChans; ++ch)
                s += buf.getSample (ch, i);
            return s;
        };

        for (int d = 0; d <= radius; ++d)
        {
            for (const int candidate : { pos - d, pos + d })
            {
                if (candidate <= 0 || candidate >= numSamples)
                    continue;

                const auto a = monoAt (candidate - 1);
                const auto b = monoAt (candidate);

                if ((a <= 0.0f && b >= 0.0f) || (a >= 0.0f && b <= 0.0f))
                    return candidate;
            }
        }

        return juce::jlimit (0, numSamples, pos);
    }

    void applyCosineFades (juce::AudioBuffer<float>& buf, int fadeInSamples, int fadeOutSamples)
    {
        const auto n = buf.getNumSamples();
        fadeInSamples  = juce::jmin (fadeInSamples,  n / 2);
        fadeOutSamples = juce::jmin (fadeOutSamples, n / 2);

        for (int ch = 0; ch < buf.getNumChannels(); ++ch)
        {
            auto* d = buf.getWritePointer (ch);

            for (int i = 0; i < fadeInSamples; ++i)
                d[i] *= 0.5f - 0.5f * std::cos (juce::MathConstants<float>::pi * (float) i / (float) fadeInSamples);

            for (int i = 0; i < fadeOutSamples; ++i)
                d[n - 1 - i] *= 0.5f - 0.5f * std::cos (juce::MathConstants<float>::pi * (float) i / (float) fadeOutSamples);
        }
    }
}

//==============================================================================
TransientSliceEngine::TransientSliceEngine()
{
    for (auto& v : vizLevels) v.store (0.0f);
    for (auto& v : vizStates) v.store (0);
}

void TransientSliceEngine::prepare (double sampleRate, int /*maximumBlockSize*/, int numChannels)
{
    const std::scoped_lock lock (workerMutex);

    currentSampleRate.store (sampleRate);

    // 60 s of audio at the current rate. This is the only place the ring ever allocates.
    ring.prepare (juce::jlimit (1, 2, numChannels), (int) std::ceil (sampleRate * ringSeconds));

    eventFifo.reset();

    atkCoef = coefForMs (attackMs, sampleRate);
    relCoef = coefForMs (releaseMs, sampleRate);
    hpCoef  = (float) (1.0 / (1.0 + juce::MathConstants<double>::twoPi * hfCutoffHz / sampleRate));

    state = State::idle;
    envFast = envHf = hpState = hpPrevIn = 0.0f;
    samplesBelowFloor = 0;
    recordingFlag.store (false);

    vizDecimation = juce::jmax (1, (int) (sampleRate * vizSeconds / vizPoints));
    vizCounter = 0;
    vizPeak = 0.0f;
    vizRecordedThisPoint = false;
}

//==============================================================================
void TransientSliceEngine::process (const juce::AudioBuffer<float>& buffer, int numSamples,
                                    const EngineParameters& p, double hostBpm) noexcept
{
    const auto numChans = juce::jmin (buffer.getNumChannels(), ring.getNumChannels());

    if (numSamples <= 0 || numChans <= 0 || ring.getCapacity() <= 0)
        return;

    const auto blockStart = ring.getTotalWritten();
    ring.write (buffer, numSamples);
    const auto blockEnd = blockStart + numSamples;

    const auto sr          = currentSampleRate.load (std::memory_order_relaxed);
    const auto thrLin      = dbToGain (p.thresholdDb);
    const auto floorLin    = dbToGain (juce::jmin (p.floorDb, p.thresholdDb - (float) minHysteresisDb));
    const auto holdSamples = (int64_t) (p.holdMs * 0.001 * sr);
    const auto preRoll     = (int64_t) (p.preRollMs * 0.001 * sr);
    const auto tailPad     = (int64_t) (tailPadMs * 0.001 * sr);
    const auto maxLength   = (int64_t) ring.getCapacity() / 2;   // leaves the worker plenty of headroom
    const auto oldestValid = juce::jmax<int64_t> (0, blockEnd - ring.getCapacity() + 1);

    // Disarming mid-slice finalises what we have so far.
    if (! p.armed && state == State::recording)
        closeSlice (blockStart, blockStart, p);

    const float* chans[2] = { buffer.getReadPointer (0), buffer.getReadPointer (numChans > 1 ? 1 : 0) };
    const auto monoScale = 1.0f / (float) numChans;

    for (int i = 0; i < numSamples; ++i)
    {
        float peak = 0.0f, mono = 0.0f;

        for (int ch = 0; ch < numChans; ++ch)
        {
            const auto s = chans[ch][i];
            peak = juce::jmax (peak, std::abs (s));
            mono += s;
        }

        mono *= monoScale;

        // Stage 1: fast-attack / slow-release peak envelope (overall level)
        envFast = peak > envFast ? atkCoef * envFast + (1.0f - atkCoef) * peak
                                 : relCoef * envFast + (1.0f - relCoef) * peak;

        // Stage 2: high-frequency energy (one-pole HPF -> same envelope) catches sharp attacks early
        hpState  = hpCoef * (hpState + mono - hpPrevIn);
        hpPrevIn = mono;
        const auto hf = std::abs (hpState);
        envHf = hf > envHf ? atkCoef * envHf + (1.0f - atkCoef) * hf
                           : relCoef * envHf + (1.0f - relCoef) * hf;

        const auto detector = juce::jmax (envFast, envHf * hfWeight);
        const auto absIndex = blockStart + i;

        if (state == State::idle)
        {
            if (p.armed && detector >= thrLin)
            {
                state             = State::recording;
                sliceTrigger      = absIndex;
                sliceStart        = juce::jmax (oldestValid, absIndex - preRoll);
                lastAboveFloor    = absIndex;
                samplesBelowFloor = 0;
                sliceBpm          = hostBpm;
            }
        }
        else
        {
            // The gate-off decision uses the instantaneous peak, not the 50 ms-release envelope, so
            // short clicks really are short and slice ends sit right where the sound dies away.
            // Hold time bridges the brief dips at zero crossings of low bass notes.
            if (peak >= floorLin)
            {
                lastAboveFloor = absIndex;
                samplesBelowFloor = 0;
            }
            else
            {
                ++samplesBelowFloor;
            }

            if (samplesBelowFloor >= holdSamples)
            {
                closeSlice (lastAboveFloor + tailPad, blockEnd, p);
            }
            else if (absIndex + 1 - sliceStart >= maxLength)
            {
                // Continuous signal: emit a chunk and keep recording seamlessly.
                closeSlice (absIndex + 1, blockEnd, p);
                state          = State::recording;
                sliceStart     = absIndex + 1;
                sliceTrigger   = absIndex + 1;
                lastAboveFloor = absIndex;
                sliceBpm       = hostBpm;
            }
        }

        // Visualiser decimation
        vizPeak = juce::jmax (vizPeak, peak);
        vizRecordedThisPoint = vizRecordedThisPoint || state == State::recording;

        if (++vizCounter >= vizDecimation)
        {
            const auto idx = vizWriteIndex.load (std::memory_order_relaxed);
            vizLevels[(size_t) (idx & (vizPoints - 1))].store (vizPeak, std::memory_order_relaxed);
            vizStates[(size_t) (idx & (vizPoints - 1))].store (vizRecordedThisPoint ? 1 : 0, std::memory_order_relaxed);
            vizWriteIndex.store (idx + 1, std::memory_order_release);
            vizCounter = 0;
            vizPeak = 0.0f;
            vizRecordedThisPoint = false;
        }
    }

    recordingFlag.store (state == State::recording, std::memory_order_relaxed);
    detectorDb.store (juce::Decibels::gainToDecibels (juce::jmax (envFast, envHf * hfWeight), -100.0f),
                      std::memory_order_relaxed);
}

void TransientSliceEngine::closeSlice (int64_t endIndex, int64_t writtenEnd, const EngineParameters& p) noexcept
{
    state = State::idle;
    samplesBelowFloor = 0;

    const auto end = juce::jmin (endIndex, writtenEnd);
    const auto sr = currentSampleRate.load (std::memory_order_relaxed);
    const auto minLength = (int64_t) (p.minLengthMs * 0.001 * sr);

    if (end - sliceStart < minLength)
        return;   // click / pop - ignore

    pushEvent ({ sliceStart, sliceTrigger, end, sliceBpm });
}

void TransientSliceEngine::pushEvent (const SliceEvent& e) noexcept
{
    const auto scope = eventFifo.write (1);

    if (scope.blockSize1 > 0)
        eventStorage[(size_t) scope.startIndex1] = e;
    else if (scope.blockSize2 > 0)
        eventStorage[(size_t) scope.startIndex2] = e;
    else
        droppedSlices.fetch_add (1, std::memory_order_relaxed);   // worker stalled - queue full
}

bool TransientSliceEngine::popEvent (SliceEvent& e) noexcept
{
    const auto scope = eventFifo.read (1);

    if (scope.blockSize1 > 0)      { e = eventStorage[(size_t) scope.startIndex1]; return true; }
    if (scope.blockSize2 > 0)      { e = eventStorage[(size_t) scope.startIndex2]; return true; }
    return false;
}

//==============================================================================
int TransientSliceEngine::drainEvents (bool autoFade, const std::function<void (SampleSlicePtr)>& onSliceReady)
{
    const std::scoped_lock lock (workerMutex);

    int produced = 0;
    SliceEvent e;

    while (popEvent (e))
    {
        if (auto slice = buildSlice (e, autoFade))
        {
            ++produced;
            onSliceReady (std::move (slice));
        }
        else
        {
            droppedSlices.fetch_add (1, std::memory_order_relaxed);
        }
    }

    return produced;
}

SampleSlicePtr TransientSliceEngine::buildSlice (const SliceEvent& e, bool autoFade)
{
    const auto sr = currentSampleRate.load();
    const auto margin = (int64_t) (zeroCrossMs * 0.001 * sr);
    const auto written = ring.getTotalWritten();

    const auto readStart = juce::jmax<int64_t> (e.start - margin, written - ring.getCapacity() + 1, int64_t { 0 });
    const auto readEnd   = juce::jmin<int64_t> (e.end + margin, written);

    juce::AudioBuffer<float> raw;

    if (readEnd <= readStart || ! ring.read (readStart, readEnd, raw))
        return nullptr;

    auto s = (int) (e.start - readStart);
    auto en = (int) (juce::jmin (e.end, readEnd) - readStart);

    if (autoFade)
    {
        s  = nearestZeroCrossing (raw, s,  (int) margin);
        en = nearestZeroCrossing (raw, en, (int) margin);
    }

    if (en - s < 16)
        return nullptr;

    auto slice = std::make_shared<SampleSlice>();
    slice->sampleRate = sr;
    slice->timestamp  = juce::Time::getCurrentTime();
    slice->hostBpm    = e.bpm;
    slice->audio.setSize (raw.getNumChannels(), en - s);

    for (int ch = 0; ch < raw.getNumChannels(); ++ch)
        slice->audio.copyFrom (ch, 0, raw, ch, s, en - s);

    if (autoFade)
        applyCosineFades (slice->audio, (int) (fadeInMs * 0.001 * sr), (int) (fadeOutMs * 0.001 * sr));

    auto& a = slice->audio;
    const auto n = a.getNumSamples();
    slice->durationMs = 1000.0 * n / sr;

    // Peak / RMS
    double sumSq = 0.0;
    float pk = 0.0f;

    for (int ch = 0; ch < a.getNumChannels(); ++ch)
    {
        pk = juce::jmax (pk, a.getMagnitude (ch, 0, n));
        const auto r = a.getRMSLevel (ch, 0, n);
        sumSq += (double) r * r;
    }

    slice->peak = pk;
    slice->rms  = (float) std::sqrt (sumSq / juce::jmax (1, a.getNumChannels()));

    // Mono mixdown (used for thumbnail + pitch)
    std::vector<float> mono ((size_t) n, 0.0f);
    const auto scale = 1.0f / (float) a.getNumChannels();

    for (int ch = 0; ch < a.getNumChannels(); ++ch)
    {
        const auto* d = a.getReadPointer (ch);
        for (int i = 0; i < n; ++i)
            mono[(size_t) i] += d[i] * scale;
    }

    // Thumbnail
    const auto norm = pk > 0.0f ? 1.0f / pk : 1.0f;

    for (int t = 0; t < SampleSlice::thumbnailPoints; ++t)
    {
        const auto i0 = (int) ((int64_t) t * n / SampleSlice::thumbnailPoints);
        const auto i1 = juce::jmax (i0 + 1, (int) ((int64_t) (t + 1) * n / SampleSlice::thumbnailPoints));
        float lo = 0.0f, hi = 0.0f;

        for (int i = i0; i < juce::jmin (i1, n); ++i)
        {
            lo = juce::jmin (lo, mono[(size_t) i]);
            hi = juce::jmax (hi, mono[(size_t) i]);
        }

        slice->thumbMin[(size_t) t] = juce::jlimit (-1.0f, 1.0f, lo * norm);
        slice->thumbMax[(size_t) t] = juce::jlimit (-1.0f, 1.0f, hi * norm);
    }

    // Pitch: low-pass the mono signal (bass fundamentals) and run YIN past the attack.
    {
        juce::IIRFilter lp1, lp2;
        lp1.setCoefficients (juce::IIRCoefficients::makeLowPass (sr, 900.0));
        lp2.setCoefficients (juce::IIRCoefficients::makeLowPass (sr, 900.0));
        std::vector<float> filtered (mono);
        lp1.processSamples (filtered.data(), n);
        lp2.processSamples (filtered.data(), n);

        const auto attackSkip = (int) (juce::jlimit<int64_t> (0, n, e.trigger - (readStart + s)) + (int64_t) (0.015 * sr));
        const auto offset = attackSkip < n / 2 ? attackSkip : n / 4;

        float confidence = 0.0f;
        const auto hz = detectPitchYin (filtered.data() + offset, n - offset, sr, confidence);

        if (hz > 0.0f)
        {
            const auto midi = (int) std::lround (69.0 + 12.0 * std::log2 (hz / 440.0));

            if (midi >= 0 && midi <= 127)
            {
                slice->pitchHz  = hz;
                slice->midiNote = midi;
                slice->noteName = midiNoteToName (midi, true);
                slice->keyName  = midiNoteToName (midi, false);
            }
        }
    }

    return slice;
}

//==============================================================================
float TransientSliceEngine::detectPitchYin (const float* x, int numSamples, double sampleRate, float& confidence)
{
    confidence = 0.0f;

    constexpr double minHz = 25.0, maxHz = 1200.0;
    constexpr float absoluteThreshold = 0.15f, acceptThreshold = 0.35f;

    const auto tauMin = juce::jmax (2, (int) (sampleRate / maxHz));
    const auto tauMax = juce::jmin ((int) (sampleRate / minHz), numSamples / 2);
    const auto window = juce::jmin (numSamples - tauMax, (int) (sampleRate * 0.1));   // <= 100 ms

    if (tauMax <= tauMin + 2 || window < tauMax / 2)
        return 0.0f;

    // Skip near-silent material
    double energy = 0.0;
    for (int i = 0; i < window; ++i)
        energy += (double) x[i] * x[i];

    if (energy / window < 1.0e-8)
        return 0.0f;

    std::vector<float> d ((size_t) tauMax + 1, 0.0f);

    for (int tau = 1; tau <= tauMax; ++tau)
    {
        double sum = 0.0;
        for (int j = 0; j < window; ++j)
        {
            const auto diff = x[j] - x[j + tau];
            sum += (double) diff * diff;
        }
        d[(size_t) tau] = (float) sum;
    }

    // Cumulative mean normalised difference
    d[0] = 1.0f;
    double running = 0.0;

    for (int tau = 1; tau <= tauMax; ++tau)
    {
        running += d[(size_t) tau];
        d[(size_t) tau] = running > 0.0 ? (float) (d[(size_t) tau] * tau / running) : 1.0f;
    }

    int best = -1;

    for (int tau = tauMin; tau < tauMax; ++tau)
    {
        if (d[(size_t) tau] < absoluteThreshold)
        {
            while (tau + 1 < tauMax && d[(size_t) tau + 1] < d[(size_t) tau])
                ++tau;
            best = tau;
            break;
        }
    }

    if (best < 0)
    {
        auto minVal = 1.0f;
        for (int tau = tauMin; tau < tauMax; ++tau)
            if (d[(size_t) tau] < minVal) { minVal = d[(size_t) tau]; best = tau; }

        if (best < 0 || minVal > acceptThreshold)
            return 0.0f;
    }

    // Parabolic interpolation
    auto refined = (double) best;

    if (best > 1 && best < tauMax)
    {
        const auto s0 = d[(size_t) best - 1], s1 = d[(size_t) best], s2 = d[(size_t) best + 1];
        const auto denom = 2.0 * (2.0 * s1 - s2 - s0);
        if (std::abs (denom) > 1.0e-12)
            refined += (s2 - s0) / denom;
    }

    confidence = 1.0f - juce::jlimit (0.0f, 1.0f, d[(size_t) best]);
    return refined > 0.0 ? (float) (sampleRate / refined) : 0.0f;
}

juce::String TransientSliceEngine::midiNoteToName (int midiNote, bool includeOctave)
{
    static const char* const names[] = { "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B" };

    if (midiNote < 0)
        return {};

    juce::String s (names[midiNote % 12]);

    if (includeOctave)
        s << (midiNote / 12 - 1);

    return s;
}

} // namespace jamslicer
