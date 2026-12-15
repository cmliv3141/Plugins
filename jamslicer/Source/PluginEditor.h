#pragma once

#include "PluginProcessor.h"
#include "UI/InputVisualizer.h"
#include "UI/JamSlicerLookAndFeel.h"
#include "UI/SliceListComponent.h"

#include <juce_audio_processors/juce_audio_processors.h>

//==============================================================================
/** Rotary knob + caption + APVTS attachment. */
class LabelledKnob final : public juce::Component
{
public:
    LabelledKnob (juce::AudioProcessorValueTreeState& state, const juce::String& paramId,
                  const juce::String& caption, juce::Colour colour);

    void resized() override;

private:
    juce::Slider slider { juce::Slider::RotaryHorizontalVerticalDrag, juce::Slider::TextBoxBelow };
    juce::Label  label;
    juce::AudioProcessorValueTreeState::SliderAttachment attachment;
};

//==============================================================================
class JamSlicerAudioProcessorEditor final : public juce::AudioProcessorEditor,
                                            public juce::DragAndDropContainer,
                                            private juce::Timer
{
public:
    explicit JamSlicerAudioProcessorEditor (JamSlicerAudioProcessor&);
    ~JamSlicerAudioProcessorEditor() override;

    void paint (juce::Graphics&) override;
    void resized() override;

protected:
    // Native drag of WAV files into Ableton (Drum Rack / Simpler / Arrangement) or the desktop.
    bool shouldDropFilesWhenDraggedExternally (const juce::DragAndDropTarget::SourceDetails&,
                                               juce::StringArray& files, bool& canMoveFiles) override;

private:
    void timerCallback() override;

    void chooseFolder (std::function<void()> afterChosen = nullptr);
    void exportSelected();
    void bulkRenameSelected();
    void updatePreviewLabel();
    void updateFolderLabel();
    void loadUiState();
    void saveUiState();
    void setStatus (const juce::String& text, juce::Colour colour);

    jamslicer::NamingTemplate currentTemplate() const;
    juce::String currentCategory() const;
    double bpmFor (const jamslicer::SampleSlice*) const;
    jamslicer::WavBitDepth currentBitDepth() const;

    JamSlicerAudioProcessor& processor;
    jamslicer::JamSlicerLookAndFeel lnf;
    juce::TooltipWindow tooltips { this, 600 };

    // --- top bar ---
    juce::Label title;
    juce::ToggleButton armButton { "ARM / AUTO-CAPTURE" };
    juce::ToggleButton fadeButton { "AUTO FADE / ZERO-X" };
    juce::AudioProcessorValueTreeState::ButtonAttachment armAttachment, fadeAttachment;
    juce::Label statusLabel;
    jamslicer::InputVisualizer visualizer;
    LabelledKnob thresholdKnob, floorKnob, holdKnob, preRollKnob, minLengthKnob;

    // --- centre ---
    jamslicer::SliceListComponent sliceList;

    // --- bottom bar ---
    juce::TextButton folderButton { "Target Folder..." };
    juce::Label folderLabel;
    juce::ComboBox formatBox;

    juce::Label prefixCaption, categoryCaption, digitsCaption;
    juce::TextEditor prefixEditor, customTagEditor;
    juce::ComboBox categoryBox, digitsBox;
    juce::ToggleButton bpmToggle { "BPM" }, keyToggle { "Key" };
    juce::Label previewLabel;

    juce::TextButton selectAllButton { "Select All" }, clearAllButton { "Clear All" },
                     deleteSelectedButton { "Delete Selected" },
                     renameButton { "Bulk Rename Selected" }, exportButton { "Export Selected" };

    std::unique_ptr<juce::FileChooser> fileChooser;
    juce::String transientStatus;
    juce::uint32 transientStatusTime = 0;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (JamSlicerAudioProcessorEditor)
};
