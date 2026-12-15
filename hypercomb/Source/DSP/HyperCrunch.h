#pragma once

#include <juce_dsp/juce_dsp.h>
#include <array>
#include <cmath>

//==============================================================================
/**
    Module C (part 2): "Hyper Crunch" OTT-style 3-band upward / downward
    compressor, plus the final hard output safety limiter.

    Bands: Linkwitz-Riley split at 88 Hz and 2.5 kHz (low band all-pass
    compensated so the bands sum flat). Each band has a fast detector and:
      - downward compression above -24 dBFS (ratio ~ 1:6)
      - upward compression below -36 dBFS (up to +24 dB, gated below -72 dBFS)

    Depth: 0..1 parallel blend (0 = untouched).
    Tilt:  -1 = downward only, 0 = both (classic OTT), +1 = upward only.
*/
class HyperCrunch
{
public:
    void prepare (const juce::dsp::ProcessSpec& spec)
    {
        sampleRate = spec.sampleRate;
        for (auto* f : { &lp1, &hp1, &lp2, &hp2, &ap2 })
        {
            f->prepare (spec);
        }
        lp1.setType (juce::dsp::LinkwitzRileyFilterType::lowpass);
        hp1.setType (juce::dsp::LinkwitzRileyFilterType::highpass);
        lp2.setType (juce::dsp::LinkwitzRileyFilterType::lowpass);
        hp2.setType (juce::dsp::LinkwitzRileyFilterType::highpass);
        ap2.setType (juce::dsp::LinkwitzRileyFilterType::allpass);
        lp1.setCutoffFrequency (88.0f);  hp1.setCutoffFrequency (88.0f);
        lp2.setCutoffFrequency (2500.0f); hp2.setCutoffFrequency (2500.0f);
        ap2.setCutoffFrequency (2500.0f);

        attack  = std::exp (-1.0f / (0.0015f * (float) sampleRate));
        release = std::exp (-1.0f / (0.090f * (float) sampleRate));
        depth.reset (sampleRate, 0.05);
        tilt.reset (sampleRate, 0.05);
        reset();
    }

    void reset()
    {
        for (auto* f : { &lp1, &hp1, &lp2, &hp2, &ap2 })
            f->reset();
        for (auto& b : env) b.fill (0.0f);
    }

    void setParameters (float depth01, float tiltBipolar)
    {
        depth.setTargetValue (juce::jlimit (0.0f, 1.0f, depth01));
        tilt.setTargetValue (juce::jlimit (-1.0f, 1.0f, tiltBipolar));
    }

    void process (juce::AudioBuffer<float>& buffer, int numSamples)
    {
        if (! depth.isSmoothing() && depth.getTargetValue() <= 0.0f)
            return;

        const int nCh = juce::jmin (2, buffer.getNumChannels());

        for (int i = 0; i < numSamples; ++i)
        {
            const float dep = depth.getNextValue();
            const float tl  = tilt.getNextValue();
            const float downAmt = juce::jlimit (0.0f, 1.0f, 1.0f - tl);
            const float upAmt   = juce::jlimit (0.0f, 1.0f, 1.0f + tl);

            for (int c = 0; c < nCh; ++c)
            {
                auto* d = buffer.getWritePointer (c);
                const float x = d[i];

                float low  = lp1.processSample (c, x);
                float rest = hp1.processSample (c, x);
                low = ap2.processSample (c, low);
                float mid  = lp2.processSample (c, rest);
                float high = hp2.processSample (c, rest);

                float bands[3] { low, mid, high };
                float out = 0.0f;
                for (int b = 0; b < 3; ++b)
                {
                    auto& e = env[(size_t) c][(size_t) b];
                    const float a = std::abs (bands[b]);
                    e = a + (a > e ? attack : release) * (e - a);

                    const float lvl = juce::Decibels::gainToDecibels (e, -100.0f);
                    float gainDb = 0.0f;
                    if (lvl > downThresh)
                        gainDb -= (lvl - downThresh) * (1.0f - 1.0f / 6.0f) * downAmt;
                    else if (lvl < upThresh && lvl > gateThresh)
                        gainDb += juce::jmin (24.0f, (upThresh - lvl) * (1.0f - 1.0f / 3.0f)) * upAmt;

                    out += bands[b] * juce::Decibels::decibelsToGain (gainDb + makeupDb[b] * dep);
                }

                d[i] = x + dep * (out - x);
            }
        }
    }

private:
    double sampleRate = 44100.0;
    juce::dsp::LinkwitzRileyFilter<float> lp1, hp1, lp2, hp2, ap2;
    std::array<std::array<float, 3>, 2> env {};
    float attack = 0.0f, release = 0.0f;
    static constexpr float downThresh = -24.0f, upThresh = -36.0f, gateThresh = -72.0f;
    static constexpr float makeupDb[3] { 4.0f, 2.0f, 4.0f };
    juce::SmoothedValue<float> depth { 0.0f }, tilt { 0.0f };
};

//==============================================================================
/** Hard output safety limiter: instant attack, smooth release, brickwall ceiling, NaN guard. */
class SafetyLimiter
{
public:
    void prepare (double sampleRate)
    {
        release = std::exp (-1.0f / (0.06f * (float) sampleRate));
        gainState = 1.0f;
    }

    void reset() { gainState = 1.0f; }

    /** Returns true if non-finite samples were found (caller should reset DSP state). */
    bool process (juce::AudioBuffer<float>& buffer, int numSamples)
    {
        const int nCh = buffer.getNumChannels();
        bool bad = false;

        for (int i = 0; i < numSamples; ++i)
        {
            float peak = 0.0f;
            for (int c = 0; c < nCh; ++c)
            {
                float& s = buffer.getWritePointer (c)[i];
                if (! std::isfinite (s)) { s = 0.0f; bad = true; }
                peak = juce::jmax (peak, std::abs (s));
            }

            const float wanted = peak > ceiling ? ceiling / peak : 1.0f;
            gainState = wanted < gainState ? wanted : wanted + release * (gainState - wanted);

            for (int c = 0; c < nCh; ++c)
            {
                float& s = buffer.getWritePointer (c)[i];
                s = juce::jlimit (-ceiling, ceiling, s * gainState);
            }
        }
        return bad;
    }

    float getGainReduction() const noexcept { return gainState; }

private:
    static constexpr float ceiling = 0.966f; // -0.3 dBFS
    float release = 0.999f, gainState = 1.0f;
};
