#pragma once

#include <juce_audio_basics/juce_audio_basics.h>
#include "FeedbackLoopShaper.h"
#include <array>
#include <atomic>
#include <vector>
#include <cmath>
#include <complex>

//==============================================================================
/**
    Module B: Ultra-Comb polyphonic bank.

    8 tuned feedback comb / Karplus-Strong lines per channel. Each line reads a
    fractional delay with 4-point, 3rd-order Hermite interpolation, runs the
    read-back through the Feedback Loop Shaper and writes it back with the input:

        y[n] = x[n] + (+/-g) * Shape( y[n - D] )

    Negative polarity halves D so the perceived pitch stays on the requested
    note while the spectrum becomes odd-harmonic only (hollow / square-like).

    Delay times and loop cutoffs are smoothed with juce::SmoothedValue: the base
    pitch glides (portamento), and the delay length is ramped sample by sample
    inside each control chunk, so LFO / envelope sweeps are zipper-free.
    All buffers are allocated in prepare(); process() never allocates.
*/
class UltraCombBank
{
public:
    static constexpr int maxVoices   = 8;
    static constexpr int maxChannels = 2;
    static constexpr float minFreq   = 8.0f;
    static constexpr float maxFreq   = 12000.0f;

    struct Targets
    {
        std::array<float, maxVoices> noteSemis {};  // per-voice pitch as (fractional) MIDI note
        int   numVoices     = 4;
        float detuneCents   = 0.0f;   // unison spread across the voices
        float width         = 0.0f;   // 0..1 stereo L/R tuning offset
        float pitchModSemis = 0.0f;   // envelope + LFO + XY offset (not glided)
        float feedback      = 0.85f;  // 0..1
        bool  negative      = false;
        float hiCutHz       = 9000.0f;
        float loCutHz       = 40.0f;
        float driveDb       = 6.0f;
        float shiftHz       = 0.0f;
        bool  algebraic     = false;
        float glideMs       = 40.0f;
    };

    void prepare (double osSampleRate, int maxChunkSize)
    {
        sampleRate = osSampleRate;
        const int maxDelay = (int) std::ceil (sampleRate / minFreq) + 8;
        bufferSize = (int) juce::nextPowerOfTwo (maxDelay);
        mask = bufferSize - 1;

        for (auto& ch : lines)
            for (auto& v : ch)
                v.buffer.assign ((size_t) bufferSize, 0.0f);

        chunkSeconds = (double) juce::jmax (1, maxChunkSize) / sampleRate;

        for (auto& ch : lines)
            for (auto& v : ch)
            {
                v.glide.reset (sampleRate, currentGlideMs * 0.001);
                v.delay.reset (sampleRate, chunkSeconds);
                v.gain.reset (sampleRate, 0.02);
            }

        hiCut.reset (sampleRate, 0.02);
        loCut.reset (sampleRate, 0.02);
        drive.reset (sampleRate, 0.02);
        shift.reset (sampleRate, 0.02);
        shiftMix.reset (sampleRate, 0.03);
        fbGain.reset (sampleRate, 0.02);
        norm.reset (sampleRate, 0.03);

        initialised = false;
        reset();
    }

    void reset()
    {
        for (auto& ch : lines)
            for (auto& v : ch)
            {
                std::fill (v.buffer.begin(), v.buffer.end(), 0.0f);
                v.shaper.reset();
            }
        writePos = 0;
    }

    void setTargets (const Targets& t)
    {
        // Glide time: only re-arm the ramps when it changes noticeably
        // (SmoothedValue::reset() would otherwise restart every glide).
        if (std::abs (t.glideMs - currentGlideMs) > 0.5f)
        {
            currentGlideMs = t.glideMs;
            for (auto& ch : lines)
                for (auto& v : ch)
                {
                    const float tgt = v.glide.getTargetValue();
                    const float cur = v.glide.getCurrentValue();
                    v.glide.reset (sampleRate, currentGlideMs * 0.001);
                    v.glide.setCurrentAndTargetValue (cur);
                    v.glide.setTargetValue (tgt);
                }
        }

        const int n = juce::jlimit (1, maxVoices, t.numVoices);

        for (int c = 0; c < maxChannels; ++c)
        {
            const float side = (c == 0 ? -1.0f : 1.0f);
            for (int v = 0; v < maxVoices; ++v)
            {
                const float spread = n > 1 ? (2.0f * (float) v / (float) (n - 1) - 1.0f) : 0.0f;
                const float alt    = (v & 1) ? -1.0f : 1.0f;
                const float cents  = t.detuneCents * spread + side * alt * t.width * 25.0f;
                auto& line = lines[(size_t) c][(size_t) v];
                const float note = t.noteSemis[(size_t) v] + cents * 0.01f;

                if (! initialised) line.glide.setCurrentAndTargetValue (note);
                else               line.glide.setTargetValue (note);

                line.gain.setTargetValue (v < n ? 1.0f : 0.0f);
            }
        }

        pitchMod = t.pitchModSemis;
        negative = t.negative;
        algebraic = t.algebraic;

        hiCut.setTargetValue (juce::jlimit (50.0f, (float) sampleRate * 0.45f, t.hiCutHz));
        loCut.setTargetValue (juce::jlimit (5.0f, 5000.0f, t.loCutHz));
        drive.setTargetValue (juce::Decibels::decibelsToGain (t.driveDb));
        shift.setTargetValue (t.shiftHz);
        shiftMix.setTargetValue (std::abs (t.shiftHz) > 0.05f ? 1.0f : 0.0f);

        // Slightly above unity at 100 %: the clipper then makes it self-oscillate musically.
        fbGain.setTargetValue (juce::jlimit (0.0f, 1.0f, t.feedback) * 1.04f);
        norm.setTargetValue (1.0f / std::sqrt ((float) n));

        if (! initialised)
        {
            for (auto* s : { &hiCut, &loCut, &drive })
                s->setCurrentAndTargetValue (s->getTargetValue());
            for (auto* s : { &shift, &shiftMix, &fbGain, &norm })
                s->setCurrentAndTargetValue (s->getTargetValue());
            for (auto& ch : lines)
                for (auto& v : ch)
                    v.gain.setCurrentAndTargetValue (v.gain.getTargetValue());
        }
        initialised = true;
    }

    /** Process one control-rate chunk in place (length <= the maxChunkSize given to prepare). */
    void process (float* const* channels, int numChannels, int numSamples)
    {
        // ---- per-chunk coefficient update (smoothers advanced by the chunk length)
        hiCut.skip (numSamples);  loCut.skip (numSamples);
        drive.skip (numSamples);  shift.skip (numSamples);
        shiftMix.skip (numSamples);

        LoopDSP::LoopCoeffs k;
        k.lpA = LoopDSP::onePoleCoeff (hiCut.getCurrentValue(), sampleRate);
        k.hpA = LoopDSP::onePoleCoeff (loCut.getCurrentValue(), sampleRate);
        const float inc = juce::MathConstants<float>::twoPi * shift.getCurrentValue() / (float) sampleRate;
        k.shiftCos = std::cos (inc);
        k.shiftSin = std::sin (inc);
        k.shiftMix = shiftMix.getCurrentValue();
        k.drive = drive.getCurrentValue();
        k.invDrive = 1.0f / k.drive;
        k.algebraic = algebraic;

        const float polarity = negative ? -1.0f : 1.0f;
        const float periodScale = negative ? 0.5f : 1.0f;

        const int nCh = juce::jmin (numChannels, maxChannels);

        for (int c = 0; c < nCh; ++c)
            for (int v = 0; v < maxVoices; ++v)
            {
                auto& line = lines[(size_t) c][(size_t) v];
                line.glide.skip (numSamples);
                const float note = line.glide.getCurrentValue() + pitchMod;
                const float f = juce::jlimit (minFreq, maxFreq, 440.0f * std::exp2 ((note - 69.0f) / 12.0f));
                line.freq = f;
                const float d = juce::jlimit (3.0f, (float) (bufferSize - 4),
                                              (float) sampleRate / f * periodScale - loopFilterDelay (f, k));
                line.delay.setTargetValue (d);
            }

        for (int v = 0; v < maxVoices; ++v)
            voiceFreqs[(size_t) v].store (0.5f * (lines[0][(size_t) v].freq + lines[1][(size_t) v].freq),
                                          std::memory_order_relaxed);

        // ---- audio
        const int startWrite = writePos;
        int w = startWrite;

        for (int c = 0; c < nCh; ++c)
        {
            auto* io = channels[c];
            w = startWrite;

            // These smoothers are shared by both channels: snapshot for the second channel.
            auto fb = fbGain;
            auto nm = norm;

            for (int i = 0; i < numSamples; ++i)
                scratch[(size_t) i] = 0.0f;

            for (int v = 0; v < maxVoices; ++v)
            {
                auto& line = lines[(size_t) c][(size_t) v];
                if (! line.gain.isSmoothing() && line.gain.getTargetValue() <= 0.0f)
                    continue; // silent voice: skip all work

                auto* buf = line.buffer.data();
                auto fbV = fb;
                int wv = startWrite;

                for (int i = 0; i < numSamples; ++i)
                {
                    const float d = line.delay.getNextValue();
                    const float g = fbV.getNextValue();
                    const float y = io[i] + polarity * g * line.shaper.process (readHermite (buf, wv, d), k);
                    buf[wv] = y;
                    wv = (wv + 1) & mask;

                    // Output level compensation for the resonant gain of the loop.
                    const float comp = std::sqrt (juce::jmax (0.012f, 1.0f - juce::jmin (g, 0.994f) * juce::jmin (g, 0.994f)));
                    scratch[(size_t) i] += y * comp * line.gain.getNextValue();
                }
                w = wv;
            }

            for (int i = 0; i < numSamples; ++i)
                io[i] = scratch[(size_t) i] * nm.getNextValue();
        }

        // Commit shared smoothers once per chunk.
        fbGain.skip (numSamples);
        norm.skip (numSamples);
        writePos = (startWrite + numSamples) & mask;
        juce::ignoreUnused (w);
    }

    float getVoiceFrequency (int v) const noexcept { return voiceFreqs[(size_t) v].load (std::memory_order_relaxed); }

    static constexpr int maxChunk = 256;

private:
    struct Line
    {
        std::vector<float> buffer;
        juce::SmoothedValue<float> glide { 45.0f };   // base pitch (semitones), portamento
        juce::SmoothedValue<float> delay { 100.0f };  // delay length in samples, ramped per chunk
        juce::SmoothedValue<float> gain  { 0.0f };    // voice on/off fade
        LoopDSP::LoopShaper shaper;
        float freq = 110.0f;
    };

    /** Phase delay (in samples) of the in-loop low-cut + high-cut at frequency f.
        Subtracting it from the delay line keeps the comb exactly in tune even
        with heavy damping (the low-cut's phase lead would otherwise pull low
        notes sharp, the high-cut's lag would pull high notes flat). */
    float loopFilterDelay (float f, const LoopDSP::LoopCoeffs& k) const noexcept
    {
        const double w = juce::MathConstants<double>::twoPi * (double) f / sampleRate;
        const std::complex<double> z1 = std::polar (1.0, -w);
        const double bl = 1.0 - (double) k.lpA;     // LP:  a / (1 - (1-a) z^-1)
        const double bh = 1.0 - (double) k.hpA;     // HP:  1 - a / (1 - (1-a) z^-1)
        const auto lp = (double) k.lpA / (1.0 - bl * z1);
        const auto hp = 1.0 - (double) k.hpA / (1.0 - bh * z1);
        const double phase = std::arg (lp) + std::arg (hp);   // negative = lag
        return (float) juce::jlimit (-64.0, 64.0, -phase / w);
    }

    /** 4-point, 3rd-order Hermite read of the sample written d samples ago. */
    inline float readHermite (const float* buf, int w, float d) const noexcept
    {
        const float pos = (float) w - d;
        const float fl = std::floor (pos);
        const float t = pos - fl;
        const int i0 = (int) fl;
        const float xm1 = buf[(i0 - 1) & mask];
        const float x0  = buf[i0 & mask];
        const float x1  = buf[(i0 + 1) & mask];
        const float x2  = buf[(i0 + 2) & mask];

        const float c1 = 0.5f * (x1 - xm1);
        const float c2 = xm1 - 2.5f * x0 + 2.0f * x1 - 0.5f * x2;
        const float c3 = 0.5f * (x2 - xm1) + 1.5f * (x0 - x1);
        return ((c3 * t + c2) * t + c1) * t + x0;
    }

    double sampleRate = 88200.0;
    double chunkSeconds = 0.001;
    int bufferSize = 0, mask = 0, writePos = 0;
    bool initialised = false;

    std::array<std::array<Line, maxVoices>, maxChannels> lines;
    std::array<float, maxChunk> scratch {};
    std::array<std::atomic<float>, maxVoices> voiceFreqs {};

    float currentGlideMs = 40.0f;
    float pitchMod = 0.0f;
    bool negative = false, algebraic = false;

    juce::SmoothedValue<float, juce::ValueSmoothingTypes::Multiplicative> hiCut { 9000.0f }, loCut { 40.0f }, drive { 2.0f };
    juce::SmoothedValue<float> shift { 0.0f }, shiftMix { 0.0f }, fbGain { 0.8f }, norm { 0.5f };
};
