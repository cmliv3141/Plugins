#include "PluginProcessor.h"
#include "PluginEditor.h"

using namespace jamslicer;

//==============================================================================
JamSlicerAudioProcessor::JamSlicerAudioProcessor()
    : AudioProcessor (BusesProperties()
                          .withInput  ("Input",  juce::AudioChannelSet::stereo(), true)
                          .withOutput ("Output", juce::AudioChannelSet::stereo(), true)),
      apvts (*this, nullptr, "JamSlicerState", createParameterLayout())
{
    thresholdParam = apvts.getRawParameterValue (ParamIDs::threshold);
    floorParam     = apvts.getRawParameterValue (ParamIDs::floor);
    holdParam      = apvts.getRawParameterValue (ParamIDs::hold);
    preRollParam   = apvts.getRawParameterValue (ParamIDs::preRoll);
    minLengthParam = apvts.getRawParameterValue (ParamIDs::minLength);
    autoFadeParam  = apvts.getRawParameterValue (ParamIDs::autoFade);
    armedParam     = apvts.getRawParameterValue (ParamIDs::armed);

    getUiState();   // make sure the node exists with defaults

    // Make sure the ring exists even if the host calls processBlock before prepareToPlay (some do).
    engine.prepare (44100.0, 512, 2);

    worker.startThread (juce::Thread::Priority::low);
    startTimerHz (10);
}

JamSlicerAudioProcessor::~JamSlicerAudioProcessor()
{
    stopTimer();
    worker.stopThread (2000);
}

juce::AudioProcessorValueTreeState::ParameterLayout JamSlicerAudioProcessor::createParameterLayout()
{
    using namespace juce;
    AudioProcessorValueTreeState::ParameterLayout layout;

    auto dbAttr = AudioParameterFloatAttributes().withLabel ("dB")
                     .withStringFromValueFunction ([] (float v, int) { return String (v, 1) + " dB"; });
    auto msAttr = AudioParameterFloatAttributes().withLabel ("ms")
                     .withStringFromValueFunction ([] (float v, int) { return String (roundToInt (v)) + " ms"; });

    layout.add (std::make_unique<AudioParameterFloat> (ParameterID { ParamIDs::threshold, 1 }, "Threshold On",
                                                       NormalisableRange<float> (-60.0f, 0.0f, 0.1f), -24.0f, dbAttr));
    layout.add (std::make_unique<AudioParameterFloat> (ParameterID { ParamIDs::floor, 1 }, "Silence Floor",
                                                       NormalisableRange<float> (-80.0f, -12.0f, 0.1f), -50.0f, dbAttr));

    NormalisableRange<float> holdRange (20.0f, 2000.0f, 1.0f);
    holdRange.setSkewForCentre (250.0f);
    layout.add (std::make_unique<AudioParameterFloat> (ParameterID { ParamIDs::hold, 1 }, "Hold / Tail Time",
                                                       holdRange, 150.0f, msAttr));

    NormalisableRange<float> preRange (1.0f, 50.0f, 0.1f);
    preRange.setSkewForCentre (10.0f);
    layout.add (std::make_unique<AudioParameterFloat> (ParameterID { ParamIDs::preRoll, 1 }, "Pre-Roll",
                                                       preRange, 10.0f,
                                                       AudioParameterFloatAttributes().withLabel ("ms")
                                                           .withStringFromValueFunction ([] (float v, int) { return String (v, 1) + " ms"; })));

    NormalisableRange<float> minRange (50.0f, 1000.0f, 1.0f);
    minRange.setSkewForCentre (200.0f);
    layout.add (std::make_unique<AudioParameterFloat> (ParameterID { ParamIDs::minLength, 1 }, "Min Slice Length",
                                                       minRange, 80.0f, msAttr));

    layout.add (std::make_unique<AudioParameterBool> (ParameterID { ParamIDs::autoFade, 1 }, "Auto Fade / Zero-Cross", true));
    layout.add (std::make_unique<AudioParameterBool> (ParameterID { ParamIDs::armed, 1 }, "Arm / Auto-Capture", false));

    return layout;
}

//==============================================================================
void JamSlicerAudioProcessor::prepareToPlay (double sampleRate, int samplesPerBlock)
{
    currentSampleRate.store (sampleRate);
    engine.prepare (sampleRate, samplesPerBlock, juce::jmax (1, getTotalNumInputChannels()));

    previewCurrent = nullptr;
    previewSeenGen = previewRequestGen.load();
    previewPlayingId.store (-1);
}

void JamSlicerAudioProcessor::releaseResources() {}

bool JamSlicerAudioProcessor::isBusesLayoutSupported (const BusesLayout& layouts) const
{
    const auto& out = layouts.getMainOutputChannelSet();

    if (out != juce::AudioChannelSet::mono() && out != juce::AudioChannelSet::stereo())
        return false;

    return layouts.getMainInputChannelSet() == out;
}

void JamSlicerAudioProcessor::processBlock (juce::AudioBuffer<float>& buffer, juce::MidiBuffer&)
{
    juce::ScopedNoDenormals noDenormals;

    const auto numSamples = buffer.getNumSamples();

    for (auto ch = getTotalNumInputChannels(); ch < getTotalNumOutputChannels(); ++ch)
        buffer.clear (ch, 0, numSamples);

    // Host tempo (for BPM naming). getPosition() is cheap and allocation-free.
    if (auto* hostPlayHead = getPlayHead())
        if (const auto position = hostPlayHead->getPosition())
            if (const auto bpm = position->getBpm())
                hostBpm.store (*bpm, std::memory_order_relaxed);

    EngineParameters p;
    p.thresholdDb = thresholdParam->load (std::memory_order_relaxed);
    p.floorDb     = floorParam->load (std::memory_order_relaxed);
    p.holdMs      = holdParam->load (std::memory_order_relaxed);
    p.preRollMs   = preRollParam->load (std::memory_order_relaxed);
    p.minLengthMs = minLengthParam->load (std::memory_order_relaxed);
    p.armed       = armedParam->load (std::memory_order_relaxed) > 0.5f;

    // Tap the input (read-only). The incoming audio passes through untouched.
    engine.process (buffer, numSamples, p, hostBpm.load (std::memory_order_relaxed));

    // The audition voice is summed on top of the pass-through only while a preview is playing.
    renderPreview (buffer, numSamples);

    audioBlockCounter.fetch_add (1, std::memory_order_release);
}

void JamSlicerAudioProcessor::renderPreview (juce::AudioBuffer<float>& buffer, int numSamples) noexcept
{
    const auto gen = previewRequestGen.load (std::memory_order_acquire);

    if (gen != previewSeenGen)
    {
        previewSeenGen = gen;
        previewCurrent = previewRequest.load (std::memory_order_acquire);
        previewPos = 0.0;
        previewPlayingId.store (previewCurrent != nullptr ? previewCurrent->id : -1, std::memory_order_relaxed);
    }

    if (previewCurrent == nullptr)
        return;

    const auto& src   = previewCurrent->audio;
    const auto  len   = src.getNumSamples();
    const auto  ratio = previewCurrent->sampleRate / currentSampleRate.load (std::memory_order_relaxed);
    const auto  srcChans = src.getNumChannels();
    const auto  outChans = buffer.getNumChannels();

    for (int i = 0; i < numSamples; ++i)
    {
        const auto idx = (int) previewPos;

        if (idx >= len - 1)
        {
            previewCurrent = nullptr;
            previewPlayingId.store (-1, std::memory_order_relaxed);
            break;
        }

        const auto frac = (float) (previewPos - idx);

        for (int ch = 0; ch < outChans; ++ch)
        {
            const auto* s = src.getReadPointer (juce::jmin (ch, srcChans - 1));
            buffer.addSample (ch, i, s[idx] + frac * (s[idx + 1] - s[idx]));
        }

        previewPos += ratio;
    }
}

//==============================================================================
void JamSlicerAudioProcessor::startPreview (int sliceId)
{
    SampleSlicePtr target;

    {
        const std::scoped_lock lock (sliceMutex);
        for (auto& s : slices)
            if (s->id == sliceId)
                target = s;
    }

    const auto now = audioBlockCounter.load (std::memory_order_acquire);

    for (auto& r : previewRetained)
        if (r.active) { r.active = false; r.retiredAtBlock = now; }

    if (target != nullptr)
        previewRetained.push_back ({ target, 0, true });

    previewRequest.store (target.get(), std::memory_order_release);
    previewRequestGen.fetch_add (1, std::memory_order_acq_rel);
}

void JamSlicerAudioProcessor::stopPreview()
{
    startPreview (-1);
}

void JamSlicerAudioProcessor::timerCallback()
{
    const auto now = audioBlockCounter.load (std::memory_order_acquire);

    previewRetained.erase (std::remove_if (previewRetained.begin(), previewRetained.end(),
                                           [now] (const Retained& r) { return ! r.active && now >= r.retiredAtBlock + 2; }),
                           previewRetained.end());
}

//==============================================================================
void JamSlicerAudioProcessor::SliceWorker::run()
{
    while (! threadShouldExit())
    {
        const auto autoFade = owner.autoFadeParam->load() > 0.5f;
        owner.engine.drainEvents (autoFade, [this] (SampleSlicePtr s) { owner.addSliceFromWorker (std::move (s)); });
        wait (15);   // polling keeps the audio thread completely free of signalling primitives
    }
}

void JamSlicerAudioProcessor::addSliceFromWorker (SampleSlicePtr slice)
{
    {
        const std::scoped_lock lock (sliceMutex);
        slice->id = nextSliceId++;
        slice->captureIndex = ++captureCounter;
        slice->customName = "Slice_" + juce::String (slice->captureIndex).paddedLeft ('0', 3);
        slices.push_back (std::move (slice));
    }

    sendChangeMessage();   // async -> listeners run on the message thread
}

std::vector<SampleSlicePtr> JamSlicerAudioProcessor::getSlices() const
{
    const std::scoped_lock lock (sliceMutex);
    return slices;
}

void JamSlicerAudioProcessor::removeSlices (const std::vector<int>& ids)
{
    if (std::find (ids.begin(), ids.end(), previewPlayingId.load()) != ids.end())
        stopPreview();

    {
        const std::scoped_lock lock (sliceMutex);
        slices.erase (std::remove_if (slices.begin(), slices.end(),
                                      [&] (const SampleSlicePtr& s) { return std::find (ids.begin(), ids.end(), s->id) != ids.end(); }),
                      slices.end());
    }

    sendChangeMessage();
}

void JamSlicerAudioProcessor::clearSlices()
{
    stopPreview();

    {
        const std::scoped_lock lock (sliceMutex);
        slices.clear();
        captureCounter = 0;
    }

    sendChangeMessage();
}

//==============================================================================
juce::ValueTree JamSlicerAudioProcessor::getUiState()
{
    auto node = apvts.state.getOrCreateChildWithName (UiStateIDs::node, nullptr);

    auto setDefault = [&node] (const juce::Identifier& id, const juce::var& v)
    {
        if (! node.hasProperty (id))
            node.setProperty (id, v, nullptr);
    };

    setDefault (UiStateIDs::exportDir,  juce::String());
    setDefault (UiStateIDs::prefix,     "Bass");
    setDefault (UiStateIDs::category,   "Growl");
    setDefault (UiStateIDs::customTag,  "");
    setDefault (UiStateIDs::includeBpm, true);
    setDefault (UiStateIDs::includeKey, true);
    setDefault (UiStateIDs::digits,     3);
    setDefault (UiStateIDs::bitDepth,   0);
    setDefault (UiStateIDs::editorW,    800);
    setDefault (UiStateIDs::editorH,    600);
    return node;
}

void JamSlicerAudioProcessor::getStateInformation (juce::MemoryBlock& destData)
{
    if (auto xml = apvts.copyState().createXml())
        copyXmlToBinary (*xml, destData);
}

void JamSlicerAudioProcessor::setStateInformation (const void* data, int sizeInBytes)
{
    if (auto xml = getXmlFromBinary (data, sizeInBytes))
        if (xml->hasTagName (apvts.state.getType()))
            apvts.replaceState (juce::ValueTree::fromXml (*xml));

    getUiState();
}

//==============================================================================
juce::AudioProcessorEditor* JamSlicerAudioProcessor::createEditor()
{
    return new JamSlicerAudioProcessorEditor (*this);
}

juce::AudioProcessor* JUCE_CALLTYPE createPluginFilter()
{
    return new JamSlicerAudioProcessor();
}
