#pragma once

#include <juce_core/juce_core.h>
#include <array>
#include <cmath>

//==============================================================================
/**
    Feedback Loop Shaper: the processing that lives *inside* every comb line's
    feedback path, so it is applied again on every trip around the loop.

      delay out -> low-cut (1-pole HP) -> high-cut (1-pole LP)
                -> frequency shifter (Hilbert / single-sideband)
                -> soft clipper (tanh or algebraic)
                -> x feedback gain (+/- polarity)

    The soft clipper bounds the loop, so even >100 % loop gain self-oscillates
    musically instead of exploding.
*/
namespace LoopDSP
{
    /** Shared per-chunk coefficients (one set for all comb lines). */
    struct LoopCoeffs
    {
        float lpA = 1.0f;          // one-pole high-cut coefficient
        float hpA = 0.0f;          // one-pole low-cut coefficient
        float shiftCos = 1.0f;     // oscillator rotation per sample (cos / sin of increment)
        float shiftSin = 0.0f;
        float shiftMix = 0.0f;     // 0 = shifter bypassed, 1 = fully shifted
        float drive = 1.0f;        // linear drive into the clipper
        float invDrive = 1.0f;
        bool algebraic = false;
    };

    inline float onePoleCoeff (float cutoffHz, double sampleRate) noexcept
    {
        return 1.0f - std::exp (-juce::MathConstants<float>::twoPi * cutoffHz / (float) sampleRate);
    }

    /** Fast, smooth tanh approximation (Padé 7/6), clamped so it is monotonic. */
    inline float fastTanh (float x) noexcept
    {
        x = juce::jlimit (-4.97f, 4.97f, x);
        const float x2 = x * x;
        const float num = x * (135135.0f + x2 * (17325.0f + x2 * (378.0f + x2)));
        const float den = 135135.0f + x2 * (62370.0f + x2 * (3150.0f + x2 * 28.0f));
        return num / den;
    }

    inline float algebraicClip (float x) noexcept
    {
        return x / std::sqrt (1.0f + x * x);
    }

    /** 90-degree phase-difference network (Olli Niemitalo's 8th-order IIR design). */
    class HilbertPair
    {
    public:
        void reset() noexcept
        {
            for (auto& s : a) s = {};
            for (auto& s : b) s = {};
            bDelay = 0.0f;
        }

        /** Produces two outputs that are ~90 deg apart from 15 Hz to 0.49 fs. */
        inline void process (float x, float& outI, float& outQ) noexcept
        {
            float ya = x;
            for (int i = 0; i < 4; ++i)
                ya = a[(size_t) i].tick (ya, coeffsA[i]);

            float yb = x;
            for (int i = 0; i < 4; ++i)
                yb = b[(size_t) i].tick (yb, coeffsB[i]);

            outI = ya;
            outQ = bDelay;   // second branch carries one extra sample delay
            bDelay = yb;
        }

    private:
        struct Section
        {
            float x1 = 0, x2 = 0, y1 = 0, y2 = 0;
            inline float tick (float x, float c) noexcept
            {
                const float y = c * (x + y2) - x2;
                x2 = x1; x1 = x;
                y2 = y1; y1 = y;
                return y;
            }
        };

        static constexpr float coeffsA[4] { 0.6923878f, 0.9360654322959f, 0.9882295226860f, 0.9987488452737f };
        static constexpr float coeffsB[4] { 0.4021921162426f, 0.8561710882420f, 0.9722909545651f, 0.9952884791278f };

        std::array<Section, 4> a {}, b {};
        float bDelay = 0.0f;
    };

    /** Per-line loop state. */
    class LoopShaper
    {
    public:
        void reset() noexcept
        {
            lp = hpState = 0.0f;
            hilbert.reset();
            oscRe = 1.0f; oscIm = 0.0f;
        }

        inline float process (float x, const LoopCoeffs& k) noexcept
        {
            // Low-cut: subtract a one-pole low-pass.
            hpState += k.hpA * (x - hpState);
            x -= hpState;

            // High-cut.
            lp += k.lpA * (x - lp);
            x = lp;

            // Frequency shifter (single-sideband modulation).
            if (k.shiftMix > 1.0e-4f)
            {
                float i, q;
                hilbert.process (x, i, q);
                // Rotate the quadrature oscillator (no per-sample trig).
                const float re = oscRe * k.shiftCos - oscIm * k.shiftSin;
                const float im = oscRe * k.shiftSin + oscIm * k.shiftCos;
                const float norm = 1.5f - 0.5f * (re * re + im * im); // keeps |osc| = 1
                oscRe = re * norm;
                oscIm = im * norm;
                const float shifted = i * oscRe - q * oscIm;
                x += k.shiftMix * (shifted - x);
            }

            // In-loop nonlinearity: unity gain for small signals, bounded for large.
            const float d = x * k.drive;
            return (k.algebraic ? algebraicClip (d) : fastTanh (d)) * k.invDrive;
        }

    private:
        float lp = 0.0f, hpState = 0.0f, oscRe = 1.0f, oscIm = 0.0f;
        HilbertPair hilbert;
    };
}
