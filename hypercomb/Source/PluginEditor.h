#pragma once

#include <juce_audio_processors/juce_audio_processors.h>
#include "PluginProcessor.h"
#include "UI/CyberLookAndFeel.h"
#include "UI/XYPad.h"
#include "UI/SpectrumDisplay.h"
#include "UI/DisperserCurve.h"

//==============================================================================
class HyperCombAudioProcessorEditor : public juce::AudioProcessorEditor,
                                      private juce::Timer
{
public:
    explicit HyperCombAudioProcessorEditor (HyperCombAudioProcessor&);
    ~HyperCombAudioProcessorEditor() override;

    void paint (juce::Graphics&) override;
    void resized() override;

private:
    using APVTS = juce::AudioProcessorValueTreeState;

    struct Knob
    {
        juce::Slider slider;
        juce::Label label;
        std::unique_ptr<APVTS::SliderAttachment> attachment;
    };

    struct Choice
    {
        juce::ComboBox box;
        juce::Label label;
        std::unique_ptr<APVTS::ComboBoxAttachment> attachment;
    };

    struct Toggle
    {
        juce::ToggleButton button;
        std::unique_ptr<APVTS::ButtonAttachment> attachment;
    };

    struct Section
    {
        juce::String title;
        juce::Colour accent;
        juce::Rectangle<int> bounds;
    };

    Knob&   makeKnob (const char* id, const juce::String& name, juce::Colour accent);
    Choice& makeChoice (const char* id, const juce::String& name, const juce::StringArray& items);
    Toggle& makeToggle (const char* id, const juce::String& text, juce::Colour accent);

    void timerCallback() override;
    void refreshPresetBox();

    static void placeKnobs (std::initializer_list<Knob*> knobs, juce::Rectangle<int> row);
    static void placeChoices (std::initializer_list<Choice*> choices, juce::Rectangle<int> row);

    HyperCombAudioProcessor& processor;
    CyberLookAndFeel lnf;

    std::vector<std::unique_ptr<Knob>> knobs;
    std::vector<std::unique_ptr<Choice>> choices;
    std::vector<std::unique_ptr<Toggle>> toggles;
    std::array<Section, 6> sections;

    // Named shortcuts for layout
    Knob *kStages, *kDispFreq, *kPinch,
         *kCombFreq, *kDetune, *kVoices, *kWidth, *kGlide,
         *kFeedback, *kDrive, *kShift, *kHiCut, *kLoCut,
         *kEnvAmt, *kEnvAtk, *kEnvRel, *kLfoRate, *kLfoDepth,
         *kCrunch, *kTilt, *kCombAmt, *kXover, *kMix, *kOut;
    Choice *cDispMode, *cCombMode, *cChord, *cSat, *cEnvTarget, *cLfoShape, *cLfoDiv, *cLfoTarget;
    Toggle *tLatch, *tPolarity, *tSync, *tSub;

    double displaySampleRate = 44100.0;
    SpectrumDisplay spectrum;
    XYPad xyPad;
    DisperserCurve disperserCurve;

    juce::ComboBox presetBox;
    juce::TextButton prevButton { "<" }, nextButton { ">" };
    juce::Label midiStatus;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (HyperCombAudioProcessorEditor)
};
