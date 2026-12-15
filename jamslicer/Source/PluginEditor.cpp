#include "PluginEditor.h"

using namespace jamslicer;

namespace
{
    const juce::StringArray categoryNames { "None", "Growl", "Yoi", "Squelch", "Sub", "Reese", "Laser", "FX", "Custom" };

    void styleCaption (juce::Label& l, const juce::String& text)
    {
        l.setText (text, juce::dontSendNotification);
        l.setFont (juce::FontOptions (12.0f).withStyle ("Bold"));
        l.setColour (juce::Label::textColourId, jamslicer::Colours::textDim);
        l.setJustificationType (juce::Justification::centredRight);
    }

    juce::File dragFolder()
    {
        // Persistent (not /tmp) so Ableton sets that reference dragged files keep working.
        return juce::File::getSpecialLocation (juce::File::userMusicDirectory)
                   .getChildFile ("JamSlicer").getChildFile ("Dragged Slices");
    }
}

//==============================================================================
LabelledKnob::LabelledKnob (juce::AudioProcessorValueTreeState& state, const juce::String& paramId,
                            const juce::String& caption, juce::Colour colour)
    : attachment (state, paramId, slider)
{
    slider.setColour (juce::Slider::rotarySliderFillColourId, colour);
    slider.setTextBoxStyle (juce::Slider::TextBoxBelow, false, 70, 16);
    slider.setColour (juce::Slider::textBoxOutlineColourId, juce::Colours::transparentBlack);
    slider.setColour (juce::Slider::textBoxBackgroundColourId, juce::Colours::transparentBlack);
    slider.setTooltip (state.getParameter (paramId)->getName (64));
    addAndMakeVisible (slider);

    label.setText (caption, juce::dontSendNotification);
    label.setFont (juce::FontOptions (11.0f).withStyle ("Bold"));
    label.setColour (juce::Label::textColourId, jamslicer::Colours::textDim);
    label.setJustificationType (juce::Justification::centred);
    addAndMakeVisible (label);
}

void LabelledKnob::resized()
{
    auto b = getLocalBounds();
    label.setBounds (b.removeFromTop (16));
    slider.setBounds (b);
}

//==============================================================================
JamSlicerAudioProcessorEditor::JamSlicerAudioProcessorEditor (JamSlicerAudioProcessor& p)
    : AudioProcessorEditor (&p),
      processor (p),
      armAttachment  (p.apvts, ParamIDs::armed,    armButton),
      fadeAttachment (p.apvts, ParamIDs::autoFade, fadeButton),
      visualizer (p.getEngine(), p.apvts),
      thresholdKnob (p.apvts, ParamIDs::threshold, "THRESHOLD", Colours::accent),
      floorKnob     (p.apvts, ParamIDs::floor,     "FLOOR",     Colours::accentAlt),
      holdKnob      (p.apvts, ParamIDs::hold,      "HOLD",      Colours::text),
      preRollKnob   (p.apvts, ParamIDs::preRoll,   "PRE-ROLL",  Colours::text),
      minLengthKnob (p.apvts, ParamIDs::minLength, "MIN LEN",   Colours::text),
      sliceList (p)
{
    setLookAndFeel (&lnf);

    // --- top bar ---
    title.setText ("JAMSLICER", juce::dontSendNotification);
    title.setFont (juce::FontOptions (20.0f).withStyle ("Bold"));
    title.setColour (juce::Label::textColourId, Colours::text);
    addAndMakeVisible (title);

    armButton.getProperties().set ("led", true);
    armButton.setColour (juce::ToggleButton::tickColourId, Colours::record);
    armButton.setTooltip ("When armed, every hit above the threshold is captured automatically");
    addAndMakeVisible (armButton);

    fadeButton.getProperties().set ("led", true);
    fadeButton.setColour (juce::ToggleButton::tickColourId, Colours::good);
    fadeButton.setTooltip ("Snap slice edges to zero crossings and apply 2 ms / 5 ms cosine fades");
    addAndMakeVisible (fadeButton);

    statusLabel.setFont (juce::FontOptions (12.0f));
    statusLabel.setColour (juce::Label::textColourId, Colours::textDim);
    statusLabel.setJustificationType (juce::Justification::centredRight);
    addAndMakeVisible (statusLabel);

    addAndMakeVisible (visualizer);
    for (auto* k : { &thresholdKnob, &floorKnob, &holdKnob, &preRollKnob, &minLengthKnob })
        addAndMakeVisible (k);

    // --- centre ---
    addAndMakeVisible (sliceList);
    sliceList.onContentChanged = [this] { updatePreviewLabel(); };

    // --- bottom bar ---
    folderButton.onClick = [this] { chooseFolder(); };
    addAndMakeVisible (folderButton);

    folderLabel.setFont (juce::FontOptions (13.0f));
    folderLabel.setColour (juce::Label::backgroundColourId, Colours::panel);
    folderLabel.setColour (juce::Label::outlineColourId, Colours::outline);
    folderLabel.setMinimumHorizontalScale (0.6f);
    addAndMakeVisible (folderLabel);

    formatBox.addItem ("24-bit WAV", 1);
    formatBox.addItem ("32-bit float WAV", 2);
    formatBox.onChange = [this] { saveUiState(); };
    addAndMakeVisible (formatBox);

    styleCaption (prefixCaption, "PREFIX");
    styleCaption (categoryCaption, "TAG");
    styleCaption (digitsCaption, "DIGITS");
    addAndMakeVisible (prefixCaption);
    addAndMakeVisible (categoryCaption);
    addAndMakeVisible (digitsCaption);

    prefixEditor.setTextToShowWhenEmpty ("Prefix", Colours::textDim);
    prefixEditor.onTextChange = [this] { saveUiState(); updatePreviewLabel(); };
    addAndMakeVisible (prefixEditor);

    for (int i = 0; i < categoryNames.size(); ++i)
        categoryBox.addItem (categoryNames[i], i + 1);
    categoryBox.onChange = [this] { customTagEditor.setEnabled (categoryBox.getText() == "Custom"); saveUiState(); updatePreviewLabel(); };
    addAndMakeVisible (categoryBox);

    customTagEditor.setTextToShowWhenEmpty ("Custom tag", Colours::textDim);
    customTagEditor.onTextChange = [this] { saveUiState(); updatePreviewLabel(); };
    addAndMakeVisible (customTagEditor);

    bpmToggle.setTooltip ("Append the host tempo, e.g. _140BPM");
    keyToggle.setTooltip ("Append the detected key, e.g. _F#");
    bpmToggle.onClick = [this] { saveUiState(); updatePreviewLabel(); };
    keyToggle.onClick = [this] { saveUiState(); updatePreviewLabel(); };
    addAndMakeVisible (bpmToggle);
    addAndMakeVisible (keyToggle);

    digitsBox.addItem ("Off", 1);
    for (int d = 1; d <= 4; ++d)
        digitsBox.addItem (juce::String (1).paddedLeft ('0', d), d + 1);
    digitsBox.onChange = [this] { saveUiState(); updatePreviewLabel(); };
    addAndMakeVisible (digitsBox);

    previewLabel.setFont (juce::FontOptions (13.0f));
    previewLabel.setColour (juce::Label::textColourId, Colours::accent);
    addAndMakeVisible (previewLabel);

    selectAllButton.onClick      = [this] { sliceList.setAllChecked (true); };
    clearAllButton.onClick       = [this] { sliceList.setAllChecked (false); };
    deleteSelectedButton.onClick = [this] { sliceList.deleteChecked(); };
    renameButton.onClick         = [this] { bulkRenameSelected(); };
    exportButton.onClick         = [this] { exportSelected(); };
    exportButton.setColour (juce::TextButton::buttonColourId, Colours::accent);
    exportButton.setColour (juce::TextButton::textColourOffId, Colours::background);

    for (auto* b : { &selectAllButton, &clearAllButton, &deleteSelectedButton, &renameButton, &exportButton })
        addAndMakeVisible (b);

    loadUiState();

    // Size: 800x600 by default, resizable, remembered in the plug-in state.
    auto ui = processor.getUiState();
    setResizable (true, true);
    setResizeLimits (720, 520, 1800, 1400);
    setSize ((int) ui.getProperty (UiStateIDs::editorW, 800), (int) ui.getProperty (UiStateIDs::editorH, 600));

    startTimerHz (4);
    timerCallback();
}

JamSlicerAudioProcessorEditor::~JamSlicerAudioProcessorEditor()
{
    setLookAndFeel (nullptr);
}

//==============================================================================
void JamSlicerAudioProcessorEditor::paint (juce::Graphics& g)
{
    g.fillAll (Colours::background);

    auto b = getLocalBounds();
    g.setColour (Colours::panel.darker (0.2f));
    g.fillRect (b.removeFromTop (44));
    g.setColour (Colours::outline);
    g.drawHorizontalLine (44, 0.0f, (float) getWidth());

    g.setColour (Colours::panel.darker (0.2f));
    g.fillRect (getLocalBounds().removeFromBottom (138));
    g.setColour (Colours::outline);
    g.drawHorizontalLine (getHeight() - 138, 0.0f, (float) getWidth());
}

void JamSlicerAudioProcessorEditor::resized()
{
    auto b = getLocalBounds();

    // Top bar row 1
    {
        auto row = b.removeFromTop (44).reduced (10, 8);
        title.setBounds (row.removeFromLeft (130));
        armButton.setBounds (row.removeFromLeft (190));
        row.removeFromLeft (8);
        fadeButton.setBounds (row.removeFromLeft (190));
        row.removeFromLeft (8);
        statusLabel.setBounds (row);
    }

    // Top bar row 2: visualiser + knobs
    {
        auto row = b.removeFromTop (130).reduced (10, 8);
        const auto knobW = juce::jlimit (62, 90, row.getWidth() / 11);
        auto knobs = row.removeFromRight (knobW * 5);

        for (auto* k : { &thresholdKnob, &floorKnob, &holdKnob, &preRollKnob, &minLengthKnob })
            k->setBounds (knobs.removeFromLeft (knobW));

        row.removeFromRight (8);
        visualizer.setBounds (row);
    }

    // Bottom bar
    auto bottom = b.removeFromBottom (138).reduced (10, 8);
    {
        auto r1 = bottom.removeFromTop (26);
        folderButton.setBounds (r1.removeFromLeft (130));
        r1.removeFromLeft (6);
        formatBox.setBounds (r1.removeFromRight (150));
        r1.removeFromRight (6);
        folderLabel.setBounds (r1);
        bottom.removeFromTop (6);

        auto r2 = bottom.removeFromTop (26);
        prefixCaption.setBounds (r2.removeFromLeft (50));
        prefixEditor.setBounds (r2.removeFromLeft (juce::jmax (100, r2.getWidth() / 5)));
        r2.removeFromLeft (4);
        categoryCaption.setBounds (r2.removeFromLeft (34));
        categoryBox.setBounds (r2.removeFromLeft (100));
        r2.removeFromLeft (4);
        customTagEditor.setBounds (r2.removeFromLeft (100));
        r2.removeFromLeft (8);
        bpmToggle.setBounds (r2.removeFromLeft (64));
        keyToggle.setBounds (r2.removeFromLeft (60));
        digitsCaption.setBounds (r2.removeFromLeft (52));
        digitsBox.setBounds (r2.removeFromLeft (76));
        bottom.removeFromTop (4);

        previewLabel.setBounds (bottom.removeFromTop (22));
        bottom.removeFromTop (4);

        auto r4 = bottom.removeFromTop (30);
        const auto gap = 6;
        const auto unit = (r4.getWidth() - gap * 4) / 13;
        selectAllButton.setBounds (r4.removeFromLeft (unit * 2));      r4.removeFromLeft (gap);
        clearAllButton.setBounds (r4.removeFromLeft (unit * 2));       r4.removeFromLeft (gap);
        deleteSelectedButton.setBounds (r4.removeFromLeft (unit * 2)); r4.removeFromLeft (gap);
        renameButton.setBounds (r4.removeFromLeft (unit * 3));         r4.removeFromLeft (gap);
        exportButton.setBounds (r4);
    }

    sliceList.setBounds (b.reduced (10, 6));

    if (isShowing() || getWidth() > 0)
    {
        auto ui = processor.getUiState();
        ui.setProperty (UiStateIDs::editorW, getWidth(), nullptr);
        ui.setProperty (UiStateIDs::editorH, getHeight(), nullptr);
    }
}

//==============================================================================
void JamSlicerAudioProcessorEditor::timerCallback()
{
    const auto now = juce::Time::getMillisecondCounter();

    if (transientStatus.isNotEmpty() && now - transientStatusTime < 6000)
        return;

    transientStatus.clear();

    juce::String s;
    s << sliceList.getNumSlices() << " slices";

    if (const auto bpm = processor.getHostBpm(); bpm > 0.0)
        s << "  |  host " << juce::String (bpm, 1) << " BPM";

    if (const auto dropped = processor.getEngine().getNumDroppedSlices(); dropped > 0)
        s << "  |  " << dropped << " dropped";

    statusLabel.setText (s, juce::dontSendNotification);
    statusLabel.setColour (juce::Label::textColourId, Colours::textDim);
}

void JamSlicerAudioProcessorEditor::setStatus (const juce::String& text, juce::Colour colour)
{
    transientStatus = text;
    transientStatusTime = juce::Time::getMillisecondCounter();
    statusLabel.setText (text, juce::dontSendNotification);
    statusLabel.setColour (juce::Label::textColourId, colour);
}

//==============================================================================
void JamSlicerAudioProcessorEditor::loadUiState()
{
    auto ui = processor.getUiState();

    prefixEditor.setText (ui[UiStateIDs::prefix].toString(), false);
    customTagEditor.setText (ui[UiStateIDs::customTag].toString(), false);

    const auto catIndex = categoryNames.indexOf (ui[UiStateIDs::category].toString());
    categoryBox.setSelectedId (catIndex >= 0 ? catIndex + 1 : 2, juce::dontSendNotification);
    customTagEditor.setEnabled (categoryBox.getText() == "Custom");

    bpmToggle.setToggleState ((bool) ui[UiStateIDs::includeBpm], juce::dontSendNotification);
    keyToggle.setToggleState ((bool) ui[UiStateIDs::includeKey], juce::dontSendNotification);
    digitsBox.setSelectedId (juce::jlimit (0, 4, (int) ui[UiStateIDs::digits]) + 1, juce::dontSendNotification);
    formatBox.setSelectedId ((int) ui[UiStateIDs::bitDepth] == 1 ? 2 : 1, juce::dontSendNotification);

    updateFolderLabel();
    updatePreviewLabel();
}

void JamSlicerAudioProcessorEditor::saveUiState()
{
    auto ui = processor.getUiState();
    ui.setProperty (UiStateIDs::prefix,     prefixEditor.getText(), nullptr);
    ui.setProperty (UiStateIDs::customTag,  customTagEditor.getText(), nullptr);
    ui.setProperty (UiStateIDs::category,   categoryBox.getText(), nullptr);
    ui.setProperty (UiStateIDs::includeBpm, bpmToggle.getToggleState(), nullptr);
    ui.setProperty (UiStateIDs::includeKey, keyToggle.getToggleState(), nullptr);
    ui.setProperty (UiStateIDs::digits,     juce::jmax (0, digitsBox.getSelectedId() - 1), nullptr);
    ui.setProperty (UiStateIDs::bitDepth,   formatBox.getSelectedId() == 2 ? 1 : 0, nullptr);
}

void JamSlicerAudioProcessorEditor::updateFolderLabel()
{
    const auto path = processor.getUiState()[UiStateIDs::exportDir].toString();
    folderLabel.setText (path.isNotEmpty() ? path : juce::String ("No folder chosen"), juce::dontSendNotification);
    folderLabel.setColour (juce::Label::textColourId, path.isNotEmpty() ? Colours::text : Colours::textDim);
}

juce::String JamSlicerAudioProcessorEditor::currentCategory() const
{
    const auto c = categoryBox.getText();

    if (c == "None")   return {};
    if (c == "Custom") return NamingTemplate::sanitise (customTagEditor.getText());
    return c;
}

NamingTemplate JamSlicerAudioProcessorEditor::currentTemplate() const
{
    NamingTemplate t;
    t.prefix     = prefixEditor.getText();
    t.category   = currentCategory();
    t.includeBpm = bpmToggle.getToggleState();
    t.includeKey = keyToggle.getToggleState();
    t.digits     = juce::jmax (0, digitsBox.getSelectedId() - 1);
    return t;
}

double JamSlicerAudioProcessorEditor::bpmFor (const SampleSlice* s) const
{
    if (s != nullptr && s->hostBpm > 0.0)
        return s->hostBpm;

    return processor.getHostBpm();
}

WavBitDepth JamSlicerAudioProcessorEditor::currentBitDepth() const
{
    return formatBox.getSelectedId() == 2 ? WavBitDepth::float32 : WavBitDepth::int24;
}

void JamSlicerAudioProcessorEditor::updatePreviewLabel()
{
    const auto checked = sliceList.getCheckedSlices();
    const auto t = currentTemplate();

    juce::String example;

    if (! checked.empty())
    {
        example = t.build (bpmFor (checked.front().get()), checked.front()->keyName, 1);
    }
    else
    {
        // Illustrative example when nothing is selected
        const auto bpm = processor.getHostBpm() > 0.0 ? processor.getHostBpm() : 140.0;
        example = t.build (bpm, "F#", 1);
    }

    previewLabel.setText ("Preview:  " + example + ".wav"
                              + (checked.empty() ? juce::String ("   (no slices selected)")
                                                 : "   (" + juce::String ((int) checked.size()) + " selected)"),
                          juce::dontSendNotification);
}

//==============================================================================
void JamSlicerAudioProcessorEditor::chooseFolder (std::function<void()> afterChosen)
{
    const auto current = juce::File (processor.getUiState()[UiStateIDs::exportDir].toString());
    const auto start = current.isDirectory() ? current
                                             : juce::File::getSpecialLocation (juce::File::userMusicDirectory);

    fileChooser = std::make_unique<juce::FileChooser> ("Choose the export folder", start, "", true);

    juce::Component::SafePointer<JamSlicerAudioProcessorEditor> safe (this);

    fileChooser->launchAsync (juce::FileBrowserComponent::openMode | juce::FileBrowserComponent::canSelectDirectories,
                              [safe, afterChosen] (const juce::FileChooser& fc)
    {
        if (safe == nullptr)
            return;

        const auto result = fc.getResult();

        if (result == juce::File())
            return;

        const auto dir = result.isDirectory() ? result : result.getParentDirectory();
        safe->processor.getUiState().setProperty (UiStateIDs::exportDir, dir.getFullPathName(), nullptr);
        safe->updateFolderLabel();

        if (afterChosen)
            afterChosen();
    });
}

void JamSlicerAudioProcessorEditor::bulkRenameSelected()
{
    const auto checked = sliceList.getCheckedSlices();

    if (checked.empty())
    {
        setStatus ("Select slices to rename first", Colours::accent);
        return;
    }

    const auto t = currentTemplate();
    int index = 1;

    for (auto& s : checked)
        s->customName = t.build (bpmFor (s.get()), s->keyName, index++);

    sliceList.refreshFromProcessor();
    setStatus ("Renamed " + juce::String ((int) checked.size()) + " slices", Colours::good);
}

void JamSlicerAudioProcessorEditor::exportSelected()
{
    const auto checked = sliceList.getCheckedSlices();

    if (checked.empty())
    {
        setStatus ("Select slices to export first", Colours::accent);
        return;
    }

    const auto folder = juce::File (processor.getUiState()[UiStateIDs::exportDir].toString());

    if (processor.getUiState()[UiStateIDs::exportDir].toString().isEmpty())
    {
        juce::Component::SafePointer<JamSlicerAudioProcessorEditor> safe (this);
        chooseFolder ([safe] { if (safe != nullptr) safe->exportSelected(); });
        return;
    }

    std::vector<ExportItem> items;
    const auto category = currentCategory();

    for (auto& s : checked)
        items.push_back ({ s, s->customName, category });

    juce::Component::SafePointer<JamSlicerAudioProcessorEditor> safe (this);

    const auto started = processor.getExporter().exportAsync (std::move (items), folder, currentBitDepth(),
                                                              [safe] (const ExportResult& r)
    {
        if (safe == nullptr)
            return;

        if (r.errors.isEmpty())
            safe->setStatus ("Exported " + juce::String (r.written.size()) + " files to " + r.folder.getFileName(), Colours::good);
        else
            safe->setStatus ("Exported " + juce::String (r.written.size()) + ", failed " + juce::String (r.errors.size())
                                 + ": " + r.errors[0], Colours::record);
    });

    setStatus (started ? "Exporting " + juce::String ((int) checked.size()) + " slices..." : juce::String ("Export already running"),
               Colours::accent);
}

//==============================================================================
bool JamSlicerAudioProcessorEditor::shouldDropFilesWhenDraggedExternally (const juce::DragAndDropTarget::SourceDetails& details,
                                                                          juce::StringArray& files, bool& canMoveFiles)
{
    const auto& desc = details.description;

    if (desc["type"].toString() != SliceListComponent::dragPrefix)
        return false;

    const auto* ids = desc["ids"].getArray();

    if (ids == nullptr)
        return false;

    const auto folder = dragFolder();
    const auto category = currentCategory();

    for (auto& s : sliceList.getSlicesForIds (*ids))
    {
        if (! (s->dragFile.existsAsFile() && s->dragFileName == s->customName))
        {
            const auto file = WavBatchExporter::uniqueFileFor (folder, s->customName);
            juce::String error;

            if (! WavBatchExporter::writeSliceToFile (*s, file, currentBitDepth(), s->customName, category, error))
            {
                setStatus ("Drag failed: " + error, Colours::record);
                continue;
            }

            s->dragFile = file;
            s->dragFileName = s->customName;
        }

        files.add (s->dragFile.getFullPathName());
    }

    canMoveFiles = false;
    return ! files.isEmpty();
}
