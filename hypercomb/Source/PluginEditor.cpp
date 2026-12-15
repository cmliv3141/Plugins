#include "PluginEditor.h"
#include "Presets.h"

using namespace juce;
using namespace CyberColours;
namespace id = ParamIDs;
namespace ch = ParamChoices;

namespace
{
    constexpr int W = 900, H = 550;
    constexpr int headerH = 44;
}

//==============================================================================
HyperCombAudioProcessorEditor::HyperCombAudioProcessorEditor (HyperCombAudioProcessor& p)
    : AudioProcessorEditor (&p),
      processor (p),
      spectrum (p.spectrumFifo, displaySampleRate),
      xyPad (*p.apvts.getParameter (id::xyX), *p.apvts.getParameter (id::xyY)),
      disperserCurve (p.apvts)
{
    setLookAndFeel (&lnf);

    // ---- Disperser
    kStages   = &makeKnob (id::dispStages, "STAGES", cyan);
    kDispFreq = &makeKnob (id::dispFreq,   "FREQ",   cyan);
    kPinch    = &makeKnob (id::dispPinch,  "PINCH",  cyan);
    cDispMode = &makeChoice (id::dispMode, "MODE", ch::dispMode);

    // ---- Ultra-Comb
    cCombMode = &makeChoice (id::combMode,  "TUNING", ch::combMode);
    cChord    = &makeChoice (id::combChord, "CHORD",  ch::combChord);
    kCombFreq = &makeKnob (id::combFreq,   "BASE",   magenta);
    kDetune   = &makeKnob (id::combDetune, "DETUNE", magenta);
    kVoices   = &makeKnob (id::combVoices, "VOICES", magenta);
    kWidth    = &makeKnob (id::combWidth,  "WIDTH",  magenta);
    kGlide    = &makeKnob (id::combGlide,  "GLIDE",  magenta);
    tLatch    = &makeToggle (id::midiLatch, "MIDI LATCH", magenta);

    // ---- Feedback loop
    kFeedback = &makeKnob (id::fbAmount, "FEEDBACK", amber);
    kDrive    = &makeKnob (id::fbDrive,  "DRIVE",    amber);
    kShift    = &makeKnob (id::fbShift,  "SHIFT",    amber);
    kHiCut    = &makeKnob (id::fbHiCut,  "HI-CUT",   amber);
    kLoCut    = &makeKnob (id::fbLoCut,  "LO-CUT",   amber);
    tPolarity = &makeToggle (id::fbPolarity, "- POLARITY", amber);
    cSat      = &makeChoice (id::fbSatType, "CLIP", ch::satType);

    // ---- Modulation
    kEnvAmt    = &makeKnob (id::envAmount,  "ENV AMT", lime);
    kEnvAtk    = &makeKnob (id::envAttack,  "ATTACK",  lime);
    kEnvRel    = &makeKnob (id::envRelease, "RELEASE", lime);
    cEnvTarget = &makeChoice (id::envTarget, "ENV >", ch::modTarget);
    kLfoRate   = &makeKnob (id::lfoRate,  "LFO HZ", lime);
    kLfoDepth  = &makeKnob (id::lfoDepth, "DEPTH",  lime);
    cLfoShape  = &makeChoice (id::lfoShape, "SHAPE", ch::lfoShape);
    tSync      = &makeToggle (id::lfoSync, "SYNC", lime);
    cLfoDiv    = &makeChoice (id::lfoDiv, "DIV", ch::lfoDiv);
    cLfoTarget = &makeChoice (id::lfoTarget, "LFO >", ch::modTarget);

    // ---- Output / sub / dry-wet
    kCrunch  = &makeKnob (id::crunch,     "CRUNCH",  violet);
    kTilt    = &makeKnob (id::crunchTilt, "TILT",    violet);
    kCombAmt = &makeKnob (id::combAmount, "COMB",    violet);
    kXover   = &makeKnob (id::subXover,   "SUB XO",  violet);
    kMix     = &makeKnob (id::mix,        "DRY/WET", violet);
    kOut     = &makeKnob (id::outGain,    "OUTPUT",  violet);
    tSub     = &makeToggle (id::subBypass, "SUB SAFE", violet);

    sections = {{
        { "PHASE DISPERSER", cyan,    {} },
        { "ULTRA-COMB",      magenta, {} },
        { "FEEDBACK LOOP",   amber,   {} },
        { "XY MACRO",        magenta, {} },
        { "SUB-BYPASS / DRY-WET", violet, {} },
        { "MODULATION",      lime,    {} },
    }};

    addAndMakeVisible (spectrum);
    addAndMakeVisible (xyPad);
    addAndMakeVisible (disperserCurve);

    // ---- Preset bar
    addAndMakeVisible (presetBox);
    addAndMakeVisible (prevButton);
    addAndMakeVisible (nextButton);
    refreshPresetBox();
    presetBox.onChange = [this]
    {
        const int idx = presetBox.getSelectedItemIndex();
        if (idx >= 0 && idx != processor.getCurrentProgram())
            processor.setCurrentProgram (idx);
    };
    auto step = [this] (int delta)
    {
        const int n = processor.getNumPrograms();
        processor.setCurrentProgram ((processor.getCurrentProgram() + delta + n) % n);
        refreshPresetBox();
    };
    prevButton.onClick = [step] { step (-1); };
    nextButton.onClick = [step] { step (+1); };

    midiStatus.setFont (FontOptions (11.0f));
    midiStatus.setJustificationType (Justification::centredRight);
    midiStatus.setColour (Label::textColourId, dimText);
    addAndMakeVisible (midiStatus);

    setSize (W, H);
    startTimerHz (60);
}

HyperCombAudioProcessorEditor::~HyperCombAudioProcessorEditor()
{
    stopTimer();
    setLookAndFeel (nullptr);
}

//==============================================================================
HyperCombAudioProcessorEditor::Knob& HyperCombAudioProcessorEditor::makeKnob (const char* paramId, const String& name, Colour accent)
{
    auto k = std::make_unique<Knob>();
    k->slider.setSliderStyle (Slider::RotaryHorizontalVerticalDrag);
    k->slider.setTextBoxStyle (Slider::TextBoxBelow, false, 64, 14);
    k->slider.setColour (Slider::rotarySliderFillColourId, accent);
    k->slider.setPopupDisplayEnabled (false, false, nullptr);
    k->slider.setColour (Slider::textBoxOutlineColourId, Colours::transparentBlack);
    k->label.setText (name, dontSendNotification);
    k->label.setJustificationType (Justification::centred);
    k->label.setFont (FontOptions (10.0f, Font::bold));
    k->label.setColour (Label::textColourId, accent.interpolatedWith (text, 0.45f));
    addAndMakeVisible (k->slider);
    addAndMakeVisible (k->label);
    k->attachment = std::make_unique<APVTS::SliderAttachment> (processor.apvts, paramId, k->slider);
    knobs.push_back (std::move (k));
    return *knobs.back();
}

HyperCombAudioProcessorEditor::Choice& HyperCombAudioProcessorEditor::makeChoice (const char* paramId, const String& name, const StringArray& items)
{
    auto c = std::make_unique<Choice>();
    c->box.addItemList (items, 1);
    c->label.setText (name, dontSendNotification);
    c->label.setFont (FontOptions (9.5f, Font::bold));
    c->label.setColour (Label::textColourId, dimText.brighter (0.3f));
    c->label.setJustificationType (Justification::centredLeft);
    addAndMakeVisible (c->box);
    addAndMakeVisible (c->label);
    c->attachment = std::make_unique<APVTS::ComboBoxAttachment> (processor.apvts, paramId, c->box);
    choices.push_back (std::move (c));
    return *choices.back();
}

HyperCombAudioProcessorEditor::Toggle& HyperCombAudioProcessorEditor::makeToggle (const char* paramId, const String& txt, Colour accent)
{
    auto t = std::make_unique<Toggle>();
    t->button.setButtonText (txt);
    t->button.setColour (ToggleButton::tickColourId, accent);
    addAndMakeVisible (t->button);
    t->attachment = std::make_unique<APVTS::ButtonAttachment> (processor.apvts, paramId, t->button);
    toggles.push_back (std::move (t));
    return *toggles.back();
}

void HyperCombAudioProcessorEditor::refreshPresetBox()
{
    presetBox.clear (dontSendNotification);
    for (int i = 0; i < processor.getNumPrograms(); ++i)
        presetBox.addItem (processor.getProgramName (i), i + 1);
    presetBox.setSelectedItemIndex (processor.getCurrentProgram(), dontSendNotification);
}

//==============================================================================
void HyperCombAudioProcessorEditor::timerCallback()
{
    displaySampleRate = processor.getSampleRate() > 0.0 ? processor.getSampleRate() : 44100.0;

    std::array<float, 8> f {};
    for (int v = 0; v < 8; ++v)
        f[(size_t) v] = processor.getCombVoiceFrequency (v);
    spectrum.setCombFrequencies (f, processor.getActiveCombVoices());
    spectrum.tick();
    disperserCurve.refresh (displaySampleRate);

    if (presetBox.getSelectedItemIndex() != processor.getCurrentProgram())
        presetBox.setSelectedItemIndex (processor.getCurrentProgram(), dontSendNotification);

    const int notes = processor.getHeldMidiNoteCount();
    const String midiText = notes > 0 ? "MIDI: " + String (notes) + " note" + (notes > 1 ? "s" : "") + " tuning the comb"
                                      : "MIDI: none (Hz knob)";
    if (midiStatus.getText() != midiText)
        midiStatus.setText (midiText, dontSendNotification);

    // Envelope / LFO meters live in the modulation header.
    repaint (sections[5].bounds.withHeight (22));
}

//==============================================================================
void HyperCombAudioProcessorEditor::paint (Graphics& g)
{
    g.fillAll (background);

    // Subtle scanlines
    g.setColour (Colours::white.withAlpha (0.012f));
    for (int y = 0; y < H; y += 3)
        g.drawHorizontalLine (y, 0.0f, (float) W);

    // Header
    auto header = Rectangle<int> (0, 0, W, headerH);
    g.setGradientFill (ColourGradient (Colour (0xff0b1020), 0.0f, 0.0f, Colour (0xff120a1c), (float) W, 0.0f, false));
    g.fillRect (header);
    g.setColour (cyan.withAlpha (0.5f));
    g.drawHorizontalLine (headerH - 1, 0.0f, (float) W);

    g.setFont (FontOptions (22.0f, Font::bold));
    for (int i = 3; i >= 1; --i)
    {
        g.setColour (cyan.withAlpha (0.08f * (float) i));
        g.drawText ("HYPERCOMB", Rectangle<int> (14 - i, 6 - i, 150 + 2 * i, 32 + 2 * i), Justification::centredLeft);
    }
    g.setColour (cyan);
    g.drawText ("HYPERCOMB", Rectangle<int> (14, 6, 150, 32), Justification::centredLeft);
    g.setFont (FontOptions (9.0f));
    g.setColour (magenta.withAlpha (0.8f));
    g.drawText ("COMB / DISPERSER", Rectangle<int> (158, 10, 160, 12), Justification::centredLeft);
    g.drawText ("RESONATOR", Rectangle<int> (158, 22, 160, 12), Justification::centredLeft);

    // Section panels
    for (const auto& s : sections)
    {
        const auto r = s.bounds.toFloat();
        g.setColour (panel);
        g.fillRoundedRectangle (r, 6.0f);
        g.setColour (s.accent.withAlpha (0.35f));
        g.drawRoundedRectangle (r.reduced (0.5f), 6.0f, 1.0f);
        g.setColour (s.accent);
        g.fillRect (Rectangle<float> (r.getX() + 8.0f, r.getY() + 7.0f, 3.0f, 10.0f));
        g.setFont (FontOptions (11.0f, Font::bold));
        g.setColour (s.accent.interpolatedWith (Colours::white, 0.2f));
        g.drawText (s.title, Rectangle<float> (r.getX() + 16.0f, r.getY() + 4.0f, r.getWidth() - 20.0f, 16.0f), Justification::centredLeft);
    }

    // Live modulation meters (ENV / LFO) in the modulation header
    {
        const auto r = sections[5].bounds;
        auto meter = [&g] (Rectangle<float> m, float v, bool bipolar, const String& name)
        {
            g.setColour (Colour (0xff05070c)); g.fillRoundedRectangle (m, 2.0f);
            g.setColour (lime.withAlpha (0.85f));
            if (bipolar)
            {
                const float c = m.getCentreX(), x = c + v * m.getWidth() * 0.5f;
                g.fillRect (Rectangle<float>::leftTopRightBottom (jmin (c, x), m.getY(), jmax (c, x), m.getBottom()));
            }
            else
                g.fillRect (m.withWidth (m.getWidth() * jlimit (0.0f, 1.0f, v)));
            g.setColour (dimText); g.setFont (FontOptions (8.5f));
            g.drawText (name, m.translated (-24.0f, 0.0f).withWidth (22.0f), Justification::centredRight);
        };
        meter (Rectangle<float> ((float) r.getRight() - 86.0f, (float) r.getY() + 8.0f, 26.0f, 7.0f), processor.getEnvelopeValue(), false, "ENV");
        meter (Rectangle<float> ((float) r.getRight() - 34.0f, (float) r.getY() + 8.0f, 26.0f, 7.0f), processor.getLfoValue(), true, "LFO");
    }
}

//==============================================================================
void HyperCombAudioProcessorEditor::placeKnobs (std::initializer_list<Knob*> ks, Rectangle<int> row)
{
    const int w = row.getWidth() / (int) ks.size();
    for (auto* k : ks)
    {
        auto cell = row.removeFromLeft (w);
        k->label.setBounds (cell.removeFromTop (12));
        k->slider.setBounds (cell);
    }
}

void HyperCombAudioProcessorEditor::placeChoices (std::initializer_list<Choice*> cs, Rectangle<int> row)
{
    const int w = row.getWidth() / (int) cs.size();
    for (auto* c : cs)
    {
        auto cell = row.removeFromLeft (w).reduced (3, 0);
        c->label.setBounds (cell.removeFromTop (11));
        c->box.setBounds (cell.removeFromTop (20));
    }
}

void HyperCombAudioProcessorEditor::resized()
{
    // Header: preset bar
    presetBox.setBounds (360, 10, 200, 24);
    prevButton.setBounds (330, 10, 26, 24);
    nextButton.setBounds (564, 10, 26, 24);
    midiStatus.setBounds (600, 12, 290, 20);

    const int pad = 8;
    const int colW = 214;
    const int topY = headerH + 6, topH = 244;
    const int botY = topY + topH + 6, botH = H - botY - pad;
    const int midX = pad + colW + pad;
    const int midW = W - 2 * (colW + 2 * pad);
    const int rightX = W - pad - colW;

    sections[0].bounds = { pad, topY, colW, topH };                 // Disperser
    sections[1].bounds = { rightX, topY, colW, topH };              // Ultra-Comb
    sections[2].bounds = { pad, botY, colW, botH };                 // Feedback
    sections[3].bounds = { midX, botY, 196, botH };                 // XY
    sections[4].bounds = { midX + 196 + pad, botY, midW - 196 - pad, botH }; // Output
    sections[5].bounds = { rightX, botY, colW, botH };              // Modulation

    spectrum.setBounds (midX, topY, midW, topH);

    auto inner = [] (Rectangle<int> r) { return r.reduced (6).withTrimmedTop (18); };

    // ---- Disperser
    {
        auto r = inner (sections[0].bounds);
        placeKnobs ({ kStages, kDispFreq, kPinch }, r.removeFromTop (92));
        r.removeFromTop (8);
        placeChoices ({ cDispMode }, r.removeFromTop (32).withTrimmedRight (90));
        r.removeFromTop (6);
        disperserCurve.setBounds (r.reduced (2, 0));
    }

    // ---- Ultra-Comb
    {
        auto r = inner (sections[1].bounds);
        placeChoices ({ cCombMode, cChord }, r.removeFromTop (32));
        r.removeFromTop (4);
        placeKnobs ({ kCombFreq, kDetune, kVoices }, r.removeFromTop (82));
        r.removeFromTop (6);
        auto row = r.removeFromTop (82);
        placeKnobs ({ kWidth, kGlide }, row.removeFromLeft (row.getWidth() * 2 / 3));
        tLatch->button.setBounds (row.reduced (2, 26));
    }

    // ---- Feedback loop
    {
        auto r = inner (sections[2].bounds);
        placeKnobs ({ kFeedback, kDrive, kShift }, r.removeFromTop (86));
        r.removeFromTop (6);
        auto row = r.removeFromTop (86);
        placeKnobs ({ kHiCut, kLoCut }, row.removeFromLeft (row.getWidth() * 2 / 3));
        tPolarity->button.setBounds (row.removeFromTop (40).reduced (2, 8));
        cSat->label.setBounds (row.removeFromTop (11).reduced (2, 0));
        cSat->box.setBounds (row.removeFromTop (20).reduced (2, 0));
    }

    // ---- XY pad
    xyPad.setBounds (inner (sections[3].bounds));

    // ---- Output
    {
        auto r = inner (sections[4].bounds);
        tSub->button.setBounds (sections[4].bounds.getRight() - 82, sections[4].bounds.getY() + 4, 76, 18);
        placeKnobs ({ kCrunch, kTilt, kCombAmt }, r.removeFromTop (r.getHeight() / 2 - 3));
        r.removeFromTop (6);
        placeKnobs ({ kXover, kMix, kOut }, r);
    }

    // ---- Modulation
    {
        auto r = inner (sections[5].bounds);
        auto envRow = r.removeFromTop (70);
        placeKnobs ({ kEnvAmt, kEnvAtk, kEnvRel }, envRow);
        r.removeFromTop (4);
        auto lfoRow = r.removeFromTop (90);
        placeKnobs ({ kLfoRate, kLfoDepth }, lfoRow.removeFromLeft (lfoRow.getWidth() * 2 / 3).withTrimmedBottom (10));
        tSync->button.setBounds (lfoRow.removeFromTop (18).reduced (4, 0));
        lfoRow.removeFromTop (3);
        cLfoDiv->label.setBounds (lfoRow.removeFromTop (11).reduced (3, 0));
        cLfoDiv->box.setBounds (lfoRow.removeFromTop (20).reduced (3, 0));
        lfoRow.removeFromTop (3);
        cLfoShape->label.setBounds (lfoRow.removeFromTop (11).reduced (3, 0));
        cLfoShape->box.setBounds (lfoRow.removeFromTop (20).reduced (3, 0));
        r.removeFromTop (6);
        placeChoices ({ cEnvTarget, cLfoTarget }, r.removeFromTop (32));
    }
}
