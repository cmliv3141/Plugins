#pragma once

#include <juce_audio_processors/juce_audio_processors.h>
#include "CyberLookAndFeel.h"

/** Central XY macro pad. X = comb pitch / spread, Y = feedback + disperser pinch.
    Each axis is bound to an automatable parameter with proper host gestures. */
class XYPad : public juce::Component
{
public:
    XYPad (juce::RangedAudioParameter& xParam, juce::RangedAudioParameter& yParam)
        : xParamRef (xParam), yParamRef (yParam),
          xAttach (xParam, [this] (float v) { x = xParamRef.convertTo0to1 (v); repaint(); }),
          yAttach (yParam, [this] (float v) { y = yParamRef.convertTo0to1 (v); repaint(); })
    {
        xAttach.sendInitialUpdate();
        yAttach.sendInitialUpdate();
    }

    void paint (juce::Graphics& g) override
    {
        using namespace CyberColours;
        auto r = getLocalBounds().toFloat();
        g.setColour (juce::Colour (0xff05070c));
        g.fillRoundedRectangle (r, 6.0f);

        // Grid
        g.setColour (panelEdge.withAlpha (0.8f));
        for (int i = 1; i < 8; ++i)
        {
            const float gx = r.getX() + r.getWidth() * (float) i / 8.0f;
            const float gy = r.getY() + r.getHeight() * (float) i / 8.0f;
            g.drawVerticalLine ((int) gx, r.getY(), r.getBottom());
            g.drawHorizontalLine ((int) gy, r.getX(), r.getRight());
        }
        g.setColour (cyan.withAlpha (0.25f));
        g.drawVerticalLine ((int) r.getCentreX(), r.getY(), r.getBottom());
        g.drawHorizontalLine ((int) r.getCentreY(), r.getX(), r.getRight());

        const float px = r.getX() + x * r.getWidth();
        const float py = r.getBottom() - y * r.getHeight();

        // Crosshair + glowing puck
        g.setColour (magenta.withAlpha (0.35f));
        g.drawVerticalLine ((int) px, r.getY(), r.getBottom());
        g.drawHorizontalLine ((int) py, r.getX(), r.getRight());
        for (int i = 4; i >= 1; --i)
        {
            g.setColour (magenta.withAlpha (0.07f * (float) i));
            g.fillEllipse (juce::Rectangle<float> (10.0f + (float) i * 7.0f, 10.0f + (float) i * 7.0f).withCentre ({ px, py }));
        }
        g.setColour (juce::Colours::white);
        g.fillEllipse (juce::Rectangle<float> (10.0f, 10.0f).withCentre ({ px, py }));

        g.setColour (dimText);
        g.setFont (juce::FontOptions (10.0f));
        g.drawText ("PITCH / SPREAD  >", r.reduced (6.0f, 3.0f), juce::Justification::bottomRight);
        g.drawText ("^ FEEDBACK / PINCH", r.reduced (6.0f, 3.0f), juce::Justification::topLeft);

        g.setColour (panelEdge.brighter (0.4f));
        g.drawRoundedRectangle (r.reduced (0.5f), 6.0f, 1.0f);
    }

    void mouseDown (const juce::MouseEvent& e) override
    {
        xAttach.beginGesture();
        yAttach.beginGesture();
        dragging = true;
        update (e);
    }

    void mouseDrag (const juce::MouseEvent& e) override { if (dragging) update (e); }

    void mouseUp (const juce::MouseEvent&) override
    {
        if (! dragging) return;
        xAttach.endGesture();
        yAttach.endGesture();
        dragging = false;
    }

    void mouseDoubleClick (const juce::MouseEvent&) override
    {
        xAttach.setValueAsCompleteGesture (xParamRef.convertFrom0to1 (0.5f));
        yAttach.setValueAsCompleteGesture (yParamRef.convertFrom0to1 (0.5f));
    }

private:
    void update (const juce::MouseEvent& e)
    {
        const auto r = getLocalBounds().toFloat();
        const float nx = juce::jlimit (0.0f, 1.0f, (e.position.x - r.getX()) / r.getWidth());
        const float ny = juce::jlimit (0.0f, 1.0f, 1.0f - (e.position.y - r.getY()) / r.getHeight());
        xAttach.setValueAsPartOfGesture (xParamRef.convertFrom0to1 (nx));
        yAttach.setValueAsPartOfGesture (yParamRef.convertFrom0to1 (ny));
    }

    juce::RangedAudioParameter& xParamRef;
    juce::RangedAudioParameter& yParamRef;
    float x = 0.5f, y = 0.5f;
    bool dragging = false;
    juce::ParameterAttachment xAttach, yAttach;
};
