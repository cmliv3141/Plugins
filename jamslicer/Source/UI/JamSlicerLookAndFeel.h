#pragma once

#include <juce_gui_basics/juce_gui_basics.h>

namespace jamslicer
{

namespace Colours
{
    inline const juce::Colour background   { 0xff121419 };
    inline const juce::Colour panel        { 0xff1a1d24 };
    inline const juce::Colour panelLight   { 0xff232731 };
    inline const juce::Colour outline      { 0xff2e333f };
    inline const juce::Colour text         { 0xffe6e8ee };
    inline const juce::Colour textDim      { 0xff8a91a3 };
    inline const juce::Colour accent       { 0xffff8a1f };   // threshold / arm
    inline const juce::Colour accentAlt    { 0xff35d0ff };   // waveform / floor
    inline const juce::Colour record       { 0xffff3b5c };
    inline const juce::Colour good         { 0xff4ee08a };
}

/** Flat, dark FabFilter/Kilohearts-ish look. */
class JamSlicerLookAndFeel final : public juce::LookAndFeel_V4
{
public:
    JamSlicerLookAndFeel()
    {
        using namespace juce;
        setColour (ResizableWindow::backgroundColourId,         Colours::background);
        setColour (Label::textColourId,                         Colours::text);
        setColour (Slider::textBoxTextColourId,                 Colours::text);
        setColour (Slider::textBoxOutlineColourId,              Colours::outline.withAlpha (0.0f));
        setColour (Slider::textBoxBackgroundColourId,           Colours::panel);
        setColour (Slider::rotarySliderFillColourId,            Colours::accent);
        setColour (Slider::rotarySliderOutlineColourId,         Colours::panelLight);
        setColour (TextButton::buttonColourId,                  Colours::panelLight);
        setColour (TextButton::buttonOnColourId,                Colours::accent);
        setColour (TextButton::textColourOffId,                 Colours::text);
        setColour (TextButton::textColourOnId,                  Colours::background);
        setColour (ToggleButton::textColourId,                  Colours::text);
        setColour (ToggleButton::tickColourId,                  Colours::accent);
        setColour (ToggleButton::tickDisabledColourId,          Colours::textDim);
        setColour (TextEditor::backgroundColourId,              Colours::panel);
        setColour (TextEditor::textColourId,                    Colours::text);
        setColour (TextEditor::outlineColourId,                 Colours::outline);
        setColour (TextEditor::focusedOutlineColourId,          Colours::accent);
        setColour (TextEditor::highlightColourId,               Colours::accent.withAlpha (0.35f));
        setColour (ComboBox::backgroundColourId,                Colours::panel);
        setColour (ComboBox::textColourId,                      Colours::text);
        setColour (ComboBox::outlineColourId,                   Colours::outline);
        setColour (ComboBox::arrowColourId,                     Colours::textDim);
        setColour (PopupMenu::backgroundColourId,               Colours::panel);
        setColour (PopupMenu::textColourId,                     Colours::text);
        setColour (PopupMenu::highlightedBackgroundColourId,    Colours::accent.withAlpha (0.8f));
        setColour (PopupMenu::highlightedTextColourId,          Colours::background);
        setColour (ListBox::backgroundColourId,                 Colours::panel);
        setColour (ListBox::outlineColourId,                    Colours::outline);
        setColour (TableHeaderComponent::backgroundColourId,    Colours::panelLight);
        setColour (TableHeaderComponent::textColourId,          Colours::textDim);
        setColour (TableHeaderComponent::outlineColourId,       Colours::outline);
        setColour (TableHeaderComponent::highlightColourId,     Colours::panelLight.brighter (0.1f));
        setColour (ScrollBar::thumbColourId,                    Colours::outline.brighter (0.3f));
        setColour (TooltipWindow::backgroundColourId,           Colours::panelLight);
        setColour (TooltipWindow::textColourId,                 Colours::text);
        setColour (AlertWindow::backgroundColourId,             Colours::panel);
        setColour (AlertWindow::textColourId,                   Colours::text);
    }

    void drawRotarySlider (juce::Graphics& g, int x, int y, int width, int height, float sliderPos,
                           float startAngle, float endAngle, juce::Slider& slider) override
    {
        using namespace juce;
        const auto bounds = Rectangle<int> (x, y, width, height).toFloat().reduced (4.0f);
        const auto radius = jmin (bounds.getWidth(), bounds.getHeight()) / 2.0f;
        const auto centre = bounds.getCentre();
        const auto lineW  = jmax (2.5f, radius * 0.14f);
        const auto arcR   = radius - lineW * 0.5f;
        const auto angle  = startAngle + sliderPos * (endAngle - startAngle);
        const auto fill   = slider.findColour (Slider::rotarySliderFillColourId);

        Path track;
        track.addCentredArc (centre.x, centre.y, arcR, arcR, 0.0f, startAngle, endAngle, true);
        g.setColour (Colours::panelLight);
        g.strokePath (track, PathStrokeType (lineW, PathStrokeType::curved, PathStrokeType::rounded));

        Path value;
        value.addCentredArc (centre.x, centre.y, arcR, arcR, 0.0f, startAngle, angle, true);
        g.setColour (fill);
        g.strokePath (value, PathStrokeType (lineW, PathStrokeType::curved, PathStrokeType::rounded));

        const auto knobR = arcR - lineW * 1.4f;
        g.setGradientFill (ColourGradient (Colours::panelLight.brighter (0.15f), centre.x, centre.y - knobR,
                                           Colours::panel, centre.x, centre.y + knobR, false));
        g.fillEllipse (Rectangle<float> (knobR * 2.0f, knobR * 2.0f).withCentre (centre));
        g.setColour (Colours::outline);
        g.drawEllipse (Rectangle<float> (knobR * 2.0f, knobR * 2.0f).withCentre (centre), 1.0f);

        const auto tip = centre.getPointOnCircumference (knobR * 0.85f, angle);
        const auto mid = centre.getPointOnCircumference (knobR * 0.35f, angle);
        g.setColour (Colours::text);
        g.drawLine ({ mid, tip }, 2.2f);
    }

    void drawToggleButton (juce::Graphics& g, juce::ToggleButton& button, bool highlighted, bool down) override
    {
        using namespace juce;

        if (! button.getProperties()["led"])
        {
            LookAndFeel_V4::drawToggleButton (g, button, highlighted, down);
            return;
        }

        // LED style pill button
        const auto b = button.getLocalBounds().toFloat().reduced (1.0f);
        const auto on = button.getToggleState();
        const auto ledColour = button.findColour (ToggleButton::tickColourId);

        g.setColour (on ? ledColour.withAlpha (0.18f) : Colours::panelLight);
        g.fillRoundedRectangle (b, 6.0f);
        g.setColour (on ? ledColour : Colours::outline.brighter (highlighted ? 0.3f : 0.0f));
        g.drawRoundedRectangle (b, 6.0f, 1.2f);

        const auto ledSize = jmin (12.0f, b.getHeight() - 8.0f);
        const auto led = Rectangle<float> (ledSize, ledSize).withCentre ({ b.getX() + 8.0f + ledSize / 2, b.getCentreY() });

        if (on)
        {
            g.setColour (ledColour.withAlpha (0.35f));
            g.fillEllipse (led.expanded (4.0f));
        }

        g.setColour (on ? ledColour : Colours::outline.brighter (0.2f));
        g.fillEllipse (led);

        g.setColour (on ? Colours::text : Colours::textDim);
        g.setFont (FontOptions (13.0f).withStyle ("Bold"));
        g.drawFittedText (button.getButtonText(), b.withTrimmedLeft (ledSize + 14.0f).toNearestInt(),
                          Justification::centredLeft, 1);
    }

    void drawButtonBackground (juce::Graphics& g, juce::Button& button, const juce::Colour& backgroundColour,
                               bool highlighted, bool down) override
    {
        auto b = button.getLocalBounds().toFloat().reduced (0.5f);
        auto c = backgroundColour;

        if (down)             c = c.brighter (0.2f);
        else if (highlighted) c = c.brighter (0.08f);

        g.setColour (c);
        g.fillRoundedRectangle (b, 4.0f);
        g.setColour (Colours::outline);
        g.drawRoundedRectangle (b, 4.0f, 1.0f);
    }

    juce::Font getTextButtonFont (juce::TextButton&, int buttonHeight) override
    {
        return juce::FontOptions (juce::jmin (14.0f, (float) buttonHeight * 0.55f));
    }

    juce::Font getLabelFont (juce::Label& l) override
    {
        return l.getFont();
    }
};

} // namespace jamslicer
