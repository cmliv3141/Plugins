#pragma once

#include <juce_audio_basics/juce_audio_basics.h>
#include <cmath>

//==============================================================================
/**
    Module C (part 1): Internal modulation sources.

    - EnvelopeFollower: peak follower on the incoming bass with separate attack /
      release. Output is mapped from -60..0 dBFS to 0..1 so it reacts musically.
    - MultiShapeLfo: sine / triangle / saw up / saw down / square / sample & hold,
      free-running in Hz or locked to the host's beat position when synced.

    Both are advanced at control rate (once per chunk) except the follower's
    detector, which runs per sample so short transients are not missed.
*/
class EnvelopeFollower
{
public:
    void prepare (double newSampleRate) { sampleRate = newSampleRate; reset(); }
    void reset() { env = 0.0f; }

    void setTimes (float attackMs, float releaseMs)
    {
        attackCoeff  = timeToCoeff (attackMs);
        releaseCoeff = timeToCoeff (releaseMs);
    }

    /** Feed a block of (mono) detector input. */
    void process (const float* x, int n) noexcept
    {
        for (int i = 0; i < n; ++i)
        {
            const float a = std::abs (x[i]);
            const float c = a > env ? attackCoeff : releaseCoeff;
            env = a + c * (env - a);
        }
        env = juce::jlimit (0.0f, 8.0f, env);
    }

    /** 0..1, logarithmically mapped. */
    float getValue() const noexcept
    {
        const float db = juce::Decibels::gainToDecibels (env, -60.0f);
        return juce::jlimit (0.0f, 1.0f, (db + 60.0f) / 60.0f);
    }

private:
    float timeToCoeff (float ms) const
    {
        return std::exp (-1.0f / (juce::jmax (0.01f, ms) * 0.001f * (float) sampleRate));
    }

    double sampleRate = 44100.0;
    float env = 0.0f, attackCoeff = 0.0f, releaseCoeff = 0.0f;
};

class MultiShapeLfo
{
public:
    enum class Shape { sine = 0, triangle, sawUp, sawDown, square, sampleHold };

    void prepare (double newSampleRate) { sampleRate = newSampleRate; reset(); }
    void reset() { phase = 0.0; held = 0.0f; smoothedOut = 0.0f; }

    /** Free-running advance by n samples. */
    void advanceFree (float rateHz, int n) noexcept
    {
        setPhase (phase + (double) rateHz * (double) n / sampleRate);
    }

    /** Host-locked: phase derived from the transport's quarter-note position. */
    void setFromBeats (double ppqPosition, double beatsPerCycle) noexcept
    {
        setPhase (ppqPosition / juce::jmax (1.0e-3, beatsPerCycle));
    }

    /** Synced but transport stopped: free-run at the tempo-derived rate. */
    void advanceAtTempo (double bpm, double beatsPerCycle, int n) noexcept
    {
        const double hz = (bpm / 60.0) / juce::jmax (1.0e-3, beatsPerCycle);
        setPhase (phase + hz * (double) n / sampleRate);
    }

    /** Bipolar output -1..1. */
    float getValue (Shape shape) noexcept
    {
        const float p = (float) phase;
        float y = 0.0f;
        switch (shape)
        {
            case Shape::sine:       y = std::sin (juce::MathConstants<float>::twoPi * p); break;
            case Shape::triangle:   y = 1.0f - 4.0f * std::abs (p - 0.5f); break;
            case Shape::sawUp:      y = 2.0f * p - 1.0f; break;
            case Shape::sawDown:    y = 1.0f - 2.0f * p; break;
            case Shape::square:     y = p < 0.5f ? 1.0f : -1.0f; break;
            case Shape::sampleHold: y = held; break;
        }
        // Tiny de-click smoothing for the discontinuous shapes (saw / square / S&H).
        smoothedOut += 0.6f * (y - smoothedOut);
        return smoothedOut;
    }

private:
    void setPhase (double newPhase) noexcept
    {
        newPhase -= std::floor (newPhase);
        if (newPhase < phase - 0.5)                     // wrapped around: new random step
            held = random.nextFloat() * 2.0f - 1.0f;
        phase = newPhase;
    }

    double sampleRate = 44100.0;
    double phase = 0.0;
    float held = 0.0f, smoothedOut = 0.0f;
    juce::Random random { 0x48c0 };
};
