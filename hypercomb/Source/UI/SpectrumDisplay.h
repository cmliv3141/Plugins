#pragma once

#include <juce_gui_basics/juce_gui_basics.h>
#include <juce_dsp/juce_dsp.h>
#include "CyberLookAndFeel.h"
#include "../DSP/SpectrumFifo.h"
#include <array>
#include <functional>

/** 60 fps FFT spectrum (rendered into a juce::Image with phosphor persistence),
    comb-tooth markers at the live voice frequencies, and a stereo phase scope. */
class SpectrumDisplay : public juce::Component
{
public:
    static constexpr int fftOrder = 11;
    static constexpr int fftSize = 1 << fftOrder;
    static constexpr int scopeSize = 512;

    SpectrumDisplay (SpectrumFifo& f, double& sr) : fifo (f), sampleRate (sr)
    {
        magnitudes.fill (-100.0f);
        setOpaque (true);
    }

    /** Called by the editor's timer: pulls audio, runs the FFT, repaints. */
    void tick()
    {
        float l[1024], r[1024];
        int got;
        while ((got = fifo.pop (l, r, 1024)) > 0)
            for (int i = 0; i < got; ++i)
            {
                ring[(size_t) ringPos] = 0.5f * (l[i] + r[i]);
                ringPos = (ringPos + 1) & (fftSize - 1);
                scopeL[(size_t) scopePos] = l[i];
                scopeR[(size_t) scopePos] = r[i];
                scopePos = (scopePos + 1) % scopeSize;
            }

        for (int i = 0; i < fftSize; ++i)
            fftData[(size_t) i] = ring[(size_t) ((ringPos + i) & (fftSize - 1))];
        std::fill (fftData.begin() + fftSize, fftData.end(), 0.0f);
        window.multiplyWithWindowingTable (fftData.data(), (size_t) fftSize);
        fft.performFrequencyOnlyForwardTransform (fftData.data());

        const float norm = 4.0f / (float) fftSize;
        for (int i = 0; i < fftSize / 2; ++i)
        {
            const float db = juce::Decibels::gainToDecibels (fftData[(size_t) i] * norm, -100.0f);
            auto& m = magnitudes[(size_t) i];
            m = db > m ? db : m - 1.2f; // fast attack, slow fall
        }

        renderImage();
        repaint();
    }

    void setCombFrequencies (const std::array<float, 8>& f, int numActive)
    {
        combFreqs = f;
        activeVoices = numActive;
    }

    void paint (juce::Graphics& g) override
    {
        using namespace CyberColours;
        g.fillAll (juce::Colour (0xff04060a));
        g.drawImageAt (image, 0, 0);

        auto r = getLocalBounds().toFloat();

        // Comb teeth: fundamental (bright) + first harmonics (faint) per active voice
        for (int v = 0; v < activeVoices; ++v)
        {
            const float f0 = combFreqs[(size_t) v];
            if (f0 <= 0.0f) continue;
            for (int h = 1; h <= 6; ++h)
            {
                const float fx = freqToX (f0 * (float) h, r.getWidth());
                if (fx > r.getRight()) break;
                g.setColour (magenta.withAlpha (h == 1 ? 0.55f : 0.14f));
                g.drawVerticalLine ((int) fx, r.getY() + (h == 1 ? 0.0f : r.getHeight() * 0.35f), r.getBottom());
            }
        }

        // Frequency labels
        g.setFont (juce::FontOptions (9.5f));
        g.setColour (dimText);
        for (float f : { 50.0f, 100.0f, 200.0f, 500.0f, 1000.0f, 2000.0f, 5000.0f, 10000.0f })
        {
            const float fx = freqToX (f, r.getWidth());
            g.drawText (f >= 1000.0f ? juce::String ((int) (f / 1000.0f)) + "k" : juce::String ((int) f),
                        juce::Rectangle<float> (fx - 15.0f, r.getBottom() - 13.0f, 30.0f, 12.0f), juce::Justification::centred);
        }

        drawPhaseScope (g, r.removeFromRight (92.0f).removeFromTop (92.0f).reduced (6.0f));

        g.setColour (panelEdge.brighter (0.4f));
        g.drawRect (getLocalBounds(), 1);
    }

    void resized() override
    {
        image = juce::Image (juce::Image::ARGB, juce::jmax (1, getWidth()), juce::jmax (1, getHeight()), true);
    }

private:
    float freqToX (float f, float w) const
    {
        return w * std::log (juce::jlimit (20.0f, 20000.0f, f) / 20.0f) / std::log (1000.0f);
    }

    void renderImage()
    {
        if (! image.isValid()) return;
        using namespace CyberColours;
        juce::Graphics g (image);
        const float w = (float) image.getWidth(), h = (float) image.getHeight();

        // Phosphor persistence: fade the previous frame instead of clearing it.
        g.setColour (juce::Colour (0xff04060a).withAlpha (0.38f));
        g.fillAll();

        // Grid
        g.setColour (panelEdge.withAlpha (0.25f));
        for (float db = -12.0f; db > -96.0f; db -= 12.0f)
            g.drawHorizontalLine ((int) dbToY (db, h), 0.0f, w);
        for (float f : { 50.0f, 100.0f, 200.0f, 500.0f, 1000.0f, 2000.0f, 5000.0f, 10000.0f })
            g.drawVerticalLine ((int) freqToX (f, w), 0.0f, h);

        juce::Path p;
        const float sr = (float) sampleRate;
        bool started = false;
        for (int px = 0; px < (int) w; px += 2)
        {
            const float f = 20.0f * std::pow (1000.0f, (float) px / w);
            const float bin = f * (float) fftSize / sr;
            const int b0 = juce::jlimit (1, fftSize / 2 - 2, (int) bin);
            const float frac = juce::jlimit (0.0f, 1.0f, bin - (float) b0);
            const float db = magnitudes[(size_t) b0] + frac * (magnitudes[(size_t) b0 + 1] - magnitudes[(size_t) b0]);
            const float y = dbToY (db, h);
            if (! started) { p.startNewSubPath ((float) px, y); started = true; }
            else p.lineTo ((float) px, y);
        }

        juce::Path fill (p);
        fill.lineTo (w, h); fill.lineTo (0.0f, h); fill.closeSubPath();
        g.setGradientFill (juce::ColourGradient (cyan.withAlpha (0.28f), 0.0f, 0.0f, violet.withAlpha (0.02f), 0.0f, h, false));
        g.fillPath (fill);
        g.setColour (cyan.withAlpha (0.25f));
        g.strokePath (p, juce::PathStrokeType (4.0f));
        g.setColour (cyan);
        g.strokePath (p, juce::PathStrokeType (1.4f));
    }

    float dbToY (float db, float h) const { return juce::jmap (juce::jlimit (-96.0f, 6.0f, db), 6.0f, -96.0f, 0.0f, h); }

    void drawPhaseScope (juce::Graphics& g, juce::Rectangle<float> r)
    {
        using namespace CyberColours;
        g.setColour (juce::Colour (0xcc05070c));
        g.fillRect (r);
        g.setColour (panelEdge.brighter (0.2f));
        g.drawRect (r, 1.0f);
        g.drawLine (r.getCentreX(), r.getY(), r.getCentreX(), r.getBottom(), 0.5f);
        g.drawLine (r.getX(), r.getCentreY(), r.getRight(), r.getCentreY(), 0.5f);

        g.setColour (lime.withAlpha (0.7f));
        const float s = r.getWidth() * 0.45f;
        for (int i = 0; i < scopeSize; i += 2)
        {
            const float L = juce::jlimit (-1.0f, 1.0f, scopeL[(size_t) i]);
            const float R = juce::jlimit (-1.0f, 1.0f, scopeR[(size_t) i]);
            const float mx = (R - L) * 0.7071f; // side -> x
            const float my = (L + R) * 0.7071f; // mid  -> y
            g.fillRect (r.getCentreX() + mx * s, r.getCentreY() - my * s, 1.2f, 1.2f);
        }
        g.setColour (dimText);
        g.setFont (juce::FontOptions (8.5f));
        g.drawText ("PHASE", r.reduced (3.0f), juce::Justification::topLeft);
    }

    SpectrumFifo& fifo;
    double& sampleRate;
    juce::dsp::FFT fft { fftOrder };
    juce::dsp::WindowingFunction<float> window { (size_t) fftSize, juce::dsp::WindowingFunction<float>::hann };
    std::array<float, fftSize> ring {};
    std::array<float, fftSize * 2> fftData {};
    std::array<float, fftSize / 2> magnitudes {};
    std::array<float, scopeSize> scopeL {}, scopeR {};
    int ringPos = 0, scopePos = 0;
    std::array<float, 8> combFreqs {};
    int activeVoices = 0;
    juce::Image image;
};
