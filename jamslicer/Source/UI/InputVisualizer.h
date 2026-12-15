#pragma once

#include "DSP/TransientSliceEngine.h"
#include "UI/JamSlicerLookAndFeel.h"

#include <juce_audio_processors/juce_audio_processors.h>

namespace jamslicer
{

/** Scrolling input level display with threshold / silence-floor lines and trigger regions. */
class InputVisualizer final : public juce::Component, private juce::Timer
{
public:
    InputVisualizer (TransientSliceEngine& e, juce::AudioProcessorValueTreeState& state)
        : engine (e),
          threshold (*state.getRawParameterValue ("thresholdOn")),
          floor (*state.getRawParameterValue ("silenceFloor")),
          armed (*state.getRawParameterValue ("armed"))
    {
        setOpaque (true);
        startTimerHz (30);
    }

    void paint (juce::Graphics& g) override
    {
        using namespace juce;
        auto b = getLocalBounds().toFloat();

        g.fillAll (Colours::panel);

        const auto toY = [&] (float db) { return jmap (jlimit (minDb, 0.0f, db), minDb, 0.0f, b.getBottom() - 2.0f, b.getY() + 2.0f); };

        // grid
        g.setColour (Colours::outline.withAlpha (0.5f));
        for (float db = -12.0f; db > minDb; db -= 12.0f)
            g.drawHorizontalLine ((int) toY (db), b.getX(), b.getRight());

        const auto writeIndex = engine.getVizWriteIndex();
        const auto n = TransientSliceEngine::vizPoints;
        const auto w = b.getWidth() / (float) n;

        // recording regions + level bars (oldest on the left)
        for (int i = 0; i < n; ++i)
        {
            const auto idx = writeIndex - n + i;
            if (idx < 0) continue;

            const auto x = b.getX() + (float) i * w;

            if (engine.getVizRecording (idx))
            {
                g.setColour (Colours::record.withAlpha (0.16f));
                g.fillRect (x, b.getY(), w + 0.5f, b.getHeight());
            }

            const auto db = Decibels::gainToDecibels (engine.getVizLevel (idx), minDb);
            const auto y = toY (db);
            g.setColour (Colours::accentAlt.withAlpha (0.85f));
            g.fillRect (x, y, jmax (1.0f, w - 0.3f), b.getBottom() - y);
        }

        // threshold + floor lines
        const auto thrDb = threshold.load();
        const auto flDb  = jmin (floor.load(), thrDb - 3.0f);

        g.setColour (Colours::accent);
        g.drawHorizontalLine ((int) toY (thrDb), b.getX(), b.getRight());
        g.setColour (Colours::textDim);
        const float dashes[] = { 4.0f, 4.0f };
        g.drawDashedLine ({ b.getX(), toY (flDb), b.getRight(), toY (flDb) }, dashes, 2, 1.0f);

        g.setFont (FontOptions (11.0f));
        g.setColour (Colours::accent);
        g.drawText ("THR " + String (thrDb, 1), b.reduced (6.0f, 0.0f).withHeight (14.0f).withY (toY (thrDb) - 15.0f),
                    Justification::right);
        g.setColour (Colours::textDim);
        g.drawText ("FLOOR " + String (flDb, 1), b.reduced (6.0f, 0.0f).withHeight (14.0f).withY (toY (flDb) + 1.0f),
                    Justification::right);

        // status badge
        auto badge = b.reduced (6.0f).removeFromTop (18.0f).removeFromLeft (70.0f);
        const auto rec = engine.isRecording();
        const auto isArmed = armed.load() > 0.5f;

        g.setColour (rec ? Colours::record : (isArmed ? Colours::accent.withAlpha (0.25f) : Colours::panelLight));
        g.fillRoundedRectangle (badge, 4.0f);
        g.setColour (rec ? Colours::text : (isArmed ? Colours::accent : Colours::textDim));
        g.setFont (FontOptions (11.0f).withStyle ("Bold"));
        g.drawText (rec ? "REC" : (isArmed ? "ARMED" : "IDLE"), badge, Justification::centred);

        g.setColour (Colours::outline);
        g.drawRect (getLocalBounds(), 1);
    }

private:
    void timerCallback() override   { repaint(); }

    static constexpr float minDb = -72.0f;

    TransientSliceEngine& engine;
    std::atomic<float>& threshold;
    std::atomic<float>& floor;
    std::atomic<float>& armed;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (InputVisualizer)
};

} // namespace jamslicer
