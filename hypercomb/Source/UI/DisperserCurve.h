#pragma once

#include <juce_audio_processors/juce_audio_processors.h>
#include "CyberLookAndFeel.h"
#include "../Parameters.h"
#include <complex>

/** Draws the disperser's group-delay curve (how long each frequency is smeared),
    computed from the same stage layout the DSP uses. */
class DisperserCurve : public juce::Component
{
public:
    explicit DisperserCurve (juce::AudioProcessorValueTreeState& s) : apvts (s) {}

    /** Call from a timer; recomputes only when the parameters changed. */
    void refresh (double sampleRate)
    {
        const int stages = (int) apvts.getRawParameterValue (ParamIDs::dispStages)->load();
        const float fc   = apvts.getRawParameterValue (ParamIDs::dispFreq)->load();
        const float pin  = apvts.getRawParameterValue (ParamIDs::dispPinch)->load() * 0.01f;
        const int mode   = (int) apvts.getRawParameterValue (ParamIDs::dispMode)->load();
        if (stages == lastStages && juce::exactlyEqual (fc, lastFc) && juce::exactlyEqual (pin, lastPinch)
            && mode == lastMode && juce::exactlyEqual (sampleRate, lastSr))
            return;
        lastStages = stages; lastFc = fc; lastPinch = pin; lastMode = mode; lastSr = sampleRate;

        const double fs = sampleRate > 0.0 ? sampleRate : 48000.0;
        const float spreadOct = (1.0f - pin) * 6.0f;
        const float q = 0.35f + 5.0f * pin * pin;

        maxDelayMs = 0.0f;
        for (int i = 0; i < numPoints; ++i)
        {
            const double f = 20.0 * std::pow (1000.0, (double) i / (numPoints - 1));
            const double w = juce::MathConstants<double>::twoPi * f / fs, dw = w * 1.0e-3;
            double tau = 0.0;
            for (int s = 0; s < stages; ++s)
            {
                const float pos = stages > 1 ? ((float) s / (float) (stages - 1) - 0.5f) : 0.0f;
                const double fs_ = juce::jlimit (10.0, fs * 0.45, (double) (fc * std::exp2 (pos * spreadOct)));
                const bool first = mode == 1 || (mode == 2 && (s & 1));
                tau += groupDelay (fs_, fs, q, first, w, dw);
            }
            delays[(size_t) i] = (float) (tau / fs * 1000.0);
            maxDelayMs = juce::jmax (maxDelayMs, delays[(size_t) i]);
        }
        repaint();
    }

    void paint (juce::Graphics& g) override
    {
        using namespace CyberColours;
        auto r = getLocalBounds().toFloat();
        g.setColour (juce::Colour (0xff05070c));
        g.fillRoundedRectangle (r, 4.0f);

        const float top = juce::jmax (1.0f, maxDelayMs);
        juce::Path p;
        for (int i = 0; i < numPoints; ++i)
        {
            const float x = r.getX() + r.getWidth() * (float) i / (float) (numPoints - 1);
            const float y = r.getBottom() - 3.0f - (r.getHeight() - 14.0f) * delays[(size_t) i] / top;
            i == 0 ? p.startNewSubPath (x, y) : p.lineTo (x, y);
        }
        g.setColour (cyan.withAlpha (0.2f));
        g.strokePath (p, juce::PathStrokeType (4.0f));
        g.setColour (cyan);
        g.strokePath (p, juce::PathStrokeType (1.3f));

        g.setColour (dimText);
        g.setFont (juce::FontOptions (8.5f));
        g.drawText ("GROUP DELAY  peak " + juce::String (maxDelayMs, 1) + " ms", r.reduced (4.0f, 2.0f), juce::Justification::topLeft);
        g.setColour (panelEdge.brighter (0.3f));
        g.drawRoundedRectangle (r.reduced (0.5f), 4.0f, 1.0f);
    }

private:
    static double phaseAt (double f, double fs, float q, bool first, double w)
    {
        using C = std::complex<double>;
        const C z1 = std::polar (1.0, -w), z2 = z1 * z1;
        if (first)
        {
            const double t = std::tan (juce::MathConstants<double>::pi * f / fs);
            const double a = (t - 1.0) / (t + 1.0);
            return std::arg ((a + z1) / (1.0 + a * z1));
        }
        const double ww = juce::MathConstants<double>::twoPi * f / fs;
        const double alpha = std::sin (ww) / (2.0 * q), cw = std::cos (ww);
        return std::arg (((1.0 - alpha) - 2.0 * cw * z1 + (1.0 + alpha) * z2)
                       / ((1.0 + alpha) - 2.0 * cw * z1 + (1.0 - alpha) * z2));
    }

    static double groupDelay (double f, double fs, float q, bool first, double w, double dw)
    {
        double d = phaseAt (f, fs, q, first, w + dw) - phaseAt (f, fs, q, first, w - dw);
        while (d >  juce::MathConstants<double>::pi) d -= juce::MathConstants<double>::twoPi;
        while (d < -juce::MathConstants<double>::pi) d += juce::MathConstants<double>::twoPi;
        return -d / (2.0 * dw); // samples
    }

    static constexpr int numPoints = 120;
    juce::AudioProcessorValueTreeState& apvts;
    std::array<float, numPoints> delays {};
    float maxDelayMs = 0.0f;
    int lastStages = -1, lastMode = -1;
    float lastFc = -1.0f, lastPinch = -1.0f;
    double lastSr = -1.0;
};
