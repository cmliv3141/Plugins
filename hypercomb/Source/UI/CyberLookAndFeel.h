#pragma once

#include <juce_gui_basics/juce_gui_basics.h>

namespace CyberColours
{
    inline const juce::Colour background   { 0xff07090f };
    inline const juce::Colour panel        { 0xff0d111b };
    inline const juce::Colour panelEdge    { 0xff1c2433 };
    inline const juce::Colour text         { 0xffc9d6ea };
    inline const juce::Colour dimText      { 0xff5d6b82 };
    inline const juce::Colour cyan         { 0xff00f0ff };
    inline const juce::Colour magenta      { 0xffff2fd0 };
    inline const juce::Colour lime         { 0xff9dff3a };
    inline const juce::Colour amber        { 0xffffb020 };
    inline const juce::Colour violet       { 0xff8f6bff };
}

/** Dark neon "oscilloscope" look: glowing arc knobs, pill toggles, flat combos. */
class CyberLookAndFeel : public juce::LookAndFeel_V4
{
public:
    CyberLookAndFeel()
    {
        using namespace CyberColours;
        setColour (juce::ResizableWindow::backgroundColourId, background);
        setColour (juce::Slider::textBoxTextColourId, text);
        setColour (juce::Slider::textBoxOutlineColourId, juce::Colours::transparentBlack);
        setColour (juce::Slider::textBoxBackgroundColourId, juce::Colours::transparentBlack);
        setColour (juce::Slider::textBoxHighlightColourId, cyan.withAlpha (0.4f));
        setColour (juce::Label::textColourId, text);
        setColour (juce::ComboBox::backgroundColourId, juce::Colour (0xff111725));
        setColour (juce::ComboBox::outlineColourId, panelEdge);
        setColour (juce::ComboBox::textColourId, text);
        setColour (juce::ComboBox::arrowColourId, cyan);
        setColour (juce::PopupMenu::backgroundColourId, juce::Colour (0xff0d111b));
        setColour (juce::PopupMenu::textColourId, text);
        setColour (juce::PopupMenu::highlightedBackgroundColourId, cyan.withAlpha (0.25f));
        setColour (juce::PopupMenu::highlightedTextColourId, juce::Colours::white);
        setColour (juce::TextButton::buttonColourId, juce::Colour (0xff111725));
        setColour (juce::TextButton::buttonOnColourId, cyan.withAlpha (0.35f));
        setColour (juce::TextButton::textColourOffId, text);
        setColour (juce::TextButton::textColourOnId, juce::Colours::white);
    }

    void drawRotarySlider (juce::Graphics& g, int x, int y, int width, int height, float pos,
                           float startAngle, float endAngle, juce::Slider& slider) override
    {
        const auto accent = slider.findColour (juce::Slider::rotarySliderFillColourId);
        auto bounds = juce::Rectangle<int> (x, y, width, height).toFloat().reduced (4.0f);
        const float radius = juce::jmin (bounds.getWidth(), bounds.getHeight()) * 0.5f;
        const auto centre = bounds.getCentre();
        const float lineW = juce::jmax (2.5f, radius * 0.16f);
        const float arcR = radius - lineW * 0.5f;
        const float angle = startAngle + pos * (endAngle - startAngle);

        // Track
        juce::Path track;
        track.addCentredArc (centre.x, centre.y, arcR, arcR, 0.0f, startAngle, endAngle, true);
        g.setColour (CyberColours::panelEdge);
        g.strokePath (track, juce::PathStrokeType (lineW, juce::PathStrokeType::curved, juce::PathStrokeType::rounded));

        // Value arc (bipolar sliders grow from the centre)
        const bool bipolar = slider.getMinimum() < 0.0 && slider.getMaximum() > 0.0;
        const float from = bipolar ? (startAngle + endAngle) * 0.5f : startAngle;
        juce::Path arc;
        arc.addCentredArc (centre.x, centre.y, arcR, arcR, 0.0f, juce::jmin (from, angle), juce::jmax (from, angle), true);
        for (int i = 3; i >= 1; --i) // glow
        {
            g.setColour (accent.withAlpha (0.08f * (float) i));
            g.strokePath (arc, juce::PathStrokeType (lineW + (float) (4 - i) * 3.0f, juce::PathStrokeType::curved, juce::PathStrokeType::rounded));
        }
        g.setColour (accent);
        g.strokePath (arc, juce::PathStrokeType (lineW, juce::PathStrokeType::curved, juce::PathStrokeType::rounded));

        // Cap
        const float capR = arcR - lineW * 1.4f;
        g.setGradientFill (juce::ColourGradient (juce::Colour (0xff1b2232), centre.x, centre.y - capR,
                                                 juce::Colour (0xff090c13), centre.x, centre.y + capR, false));
        g.fillEllipse (juce::Rectangle<float> (capR * 2.0f, capR * 2.0f).withCentre (centre));

        // Pointer
        const juce::Point<float> tip (centre.x + std::sin (angle) * capR * 0.85f, centre.y - std::cos (angle) * capR * 0.85f);
        const juce::Point<float> base (centre.x + std::sin (angle) * capR * 0.25f, centre.y - std::cos (angle) * capR * 0.25f);
        g.setColour (juce::Colours::white.withAlpha (0.9f));
        g.drawLine ({ base, tip }, 2.0f);
    }

    void drawToggleButton (juce::Graphics& g, juce::ToggleButton& b, bool highlighted, bool) override
    {
        auto r = b.getLocalBounds().toFloat().reduced (1.5f);
        const bool on = b.getToggleState();
        const auto accent = b.findColour (juce::ToggleButton::tickColourId);
        g.setColour (on ? accent.withAlpha (0.22f) : juce::Colour (0xff111725));
        g.fillRoundedRectangle (r, r.getHeight() * 0.5f);
        g.setColour (on ? accent : (highlighted ? CyberColours::dimText.brighter() : CyberColours::panelEdge.brighter (0.3f)));
        g.drawRoundedRectangle (r, r.getHeight() * 0.5f, 1.2f);
        g.setColour (on ? juce::Colours::white : CyberColours::dimText.brighter (0.4f));
        g.setFont (juce::FontOptions (11.0f, juce::Font::bold));
        g.drawFittedText (b.getButtonText(), b.getLocalBounds(), juce::Justification::centred, 1);
    }

    juce::Font getComboBoxFont (juce::ComboBox&) override { return juce::FontOptions (12.0f); }
    juce::Font getPopupMenuFont() override               { return juce::FontOptions (13.0f); }
    juce::Font getTextButtonFont (juce::TextButton&, int) override { return juce::FontOptions (12.0f, juce::Font::bold); }

    juce::Label* createSliderTextBox (juce::Slider& s) override
    {
        auto* l = LookAndFeel_V4::createSliderTextBox (s);
        l->setFont (juce::FontOptions (10.5f));
        return l;
    }
};
