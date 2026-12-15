#pragma once

#include <juce_audio_basics/juce_audio_basics.h>
#include <array>
#include <cmath>

//==============================================================================
/**
    Module A: All-pass Phase Disperser.

    A cascade of up to 64 first- or second-order all-pass sections per channel.
    Magnitude stays flat, but the phase (group delay) is rotated hard around the
    centre frequency, smearing transients into the classic "laser / zap / watery"
    disperser sound.

    - Centre:  20 Hz .. 10 kHz
    - Pinch:   0 = stages spread over ~6 octaves with low Q (smooth, watery)
               1 = every stage stacked on the centre with high Q (sharp laser chirp)
    - Stage count changes are crossfaded so automation never clicks.
    All state is fixed-size: nothing allocates after prepare().
*/
class PhaseDisperser
{
public:
    static constexpr int maxStages   = 64;
    static constexpr int maxChannels = 2;

    enum class Mode { secondOrder = 0, firstOrder, hybrid };

    void prepare (double newSampleRate)
    {
        sampleRate = newSampleRate;
        freq.reset (sampleRate, 0.03);
        pinch.reset (sampleRate, 0.03);
        freq.setCurrentAndTargetValue (freq.getTargetValue());
        pinch.setCurrentAndTargetValue (pinch.getTargetValue());
        fadeLength = juce::jmax (32, (int) (sampleRate * 0.006));
        reset();
        updateCoefficients();
    }

    void reset()
    {
        for (auto& c : state)
            for (auto& s : c)
                s = {};
        fadePos = 0;
        activeStages = targetStages;
    }

    void setTargets (float centreHz, float pinch01, int numStages, Mode newMode)
    {
        freq.setTargetValue (juce::jlimit (10.0f, 20000.0f, centreHz));
        pinch.setTargetValue (juce::jlimit (0.0f, 1.0f, pinch01));
        targetStages = juce::jlimit (0, maxStages, numStages);
        mode = newMode;
    }

    /** Processes one control-rate chunk (any length, ideally <= 64 samples). */
    void process (float* const* channels, int numChannels, int numSamples)
    {
        // Advance smoothers once per chunk and recalculate coefficients.
        freq.skip (numSamples);
        pinch.skip (numSamples);
        updateCoefficients();

        if (fadePos == 0 && targetStages != activeStages)
        {
            fadeFrom = activeStages;
            fadeTo   = targetStages;
            fadePos  = fadeLength;

            // Stages that are about to become audible start from silence.
            for (int c = 0; c < maxChannels; ++c)
                for (int s = juce::jmin (fadeFrom, fadeTo); s < maxStages; ++s)
                    if (s >= fadeFrom)
                        state[(size_t) c][(size_t) s] = {};
        }

        const int nCh = juce::jmin (numChannels, maxChannels);

        if (fadePos == 0)
        {
            if (activeStages == 0)
                return;

            for (int c = 0; c < nCh; ++c)
            {
                auto* d = channels[c];
                auto& st = state[(size_t) c];
                for (int i = 0; i < numSamples; ++i)
                {
                    float x = d[i];
                    for (int s = 0; s < activeStages; ++s)
                        x = tick (s, st[(size_t) s], x);
                    d[i] = x;
                }
            }
            return;
        }

        // Crossfading between two stage counts.
        const int runTo = juce::jmax (fadeFrom, fadeTo);
        int pos = fadePos;

        for (int c = 0; c < nCh; ++c)
        {
            auto* d = channels[c];
            auto& st = state[(size_t) c];
            pos = fadePos;

            for (int i = 0; i < numSamples; ++i)
            {
                float x = d[i];
                float a = (fadeFrom == 0) ? x : 0.0f;
                float b = (fadeTo == 0) ? x : 0.0f;

                for (int s = 0; s < runTo; ++s)
                {
                    x = tick (s, st[(size_t) s], x);
                    if (s + 1 == fadeFrom) a = x;
                    if (s + 1 == fadeTo)   b = x;
                }

                const float g = pos > 0 ? (float) pos / (float) fadeLength : 0.0f; // 1 -> 0
                d[i] = a * g + b * (1.0f - g);
                if (pos > 0) --pos;
            }
        }

        fadePos = pos;
        if (fadePos == 0)
            activeStages = fadeTo;
    }

    int getActiveStages() const noexcept { return activeStages; }

private:
    struct Coeffs { float b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0; bool firstOrder = false; };
    struct State  { float s1 = 0, s2 = 0; };

    inline float tick (int stage, State& st, float x) const noexcept
    {
        const auto& k = coeffs[(size_t) stage];
        // Transposed direct form II (covers first-order as b2 = a2 = 0).
        const float y = k.b0 * x + st.s1;
        st.s1 = k.b1 * x - k.a1 * y + st.s2;
        st.s2 = k.b2 * x - k.a2 * y;
        return y;
    }

    void updateCoefficients()
    {
        const int n = juce::jmax (activeStages, targetStages, fadeTo, 1);
        const float fc = freq.getCurrentValue();
        const float p  = pinch.getCurrentValue();
        const float spreadOct = (1.0f - p) * 6.0f;
        const float q  = 0.35f + 5.0f * p * p;
        const float nyq = (float) sampleRate * 0.45f;

        for (int s = 0; s < n; ++s)
        {
            const float pos = n > 1 ? ((float) s / (float) (n - 1) - 0.5f) : 0.0f;
            const float f = juce::jlimit (10.0f, nyq, fc * std::exp2 (pos * spreadOct));
            const bool useFirst = (mode == Mode::firstOrder) || (mode == Mode::hybrid && (s & 1) == 1);
            auto& k = coeffs[(size_t) s];

            if (useFirst)
            {
                const float t = std::tan (juce::MathConstants<float>::pi * f / (float) sampleRate);
                const float a = (t - 1.0f) / (t + 1.0f);
                k = { a, 1.0f, 0.0f, a, 0.0f, true };
            }
            else
            {
                const float w = juce::MathConstants<float>::twoPi * f / (float) sampleRate;
                const float alpha = std::sin (w) / (2.0f * q);
                const float cw = std::cos (w);
                const float a0 = 1.0f + alpha;
                const float inv = 1.0f / a0;
                k = { (1.0f - alpha) * inv, -2.0f * cw * inv, 1.0f, -2.0f * cw * inv, (1.0f - alpha) * inv, false };
            }
        }
    }

    double sampleRate = 44100.0;
    juce::SmoothedValue<float, juce::ValueSmoothingTypes::Multiplicative> freq { 600.0f };
    juce::SmoothedValue<float> pinch { 0.5f };
    Mode mode = Mode::secondOrder;

    int targetStages = 16, activeStages = 16;
    int fadeFrom = 0, fadeTo = 0, fadePos = 0, fadeLength = 256;

    std::array<Coeffs, maxStages> coeffs {};
    std::array<std::array<State, maxStages>, maxChannels> state {};
};
