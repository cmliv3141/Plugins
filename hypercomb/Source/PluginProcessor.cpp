#include "PluginProcessor.h"
#include "PluginEditor.h"
#include "Presets.h"

using namespace juce;

namespace
{
    // Semitone offsets for the 8 comb voices in Chord mode (parallel to ParamChoices::combChord).
    constexpr float chordTables[5][UltraCombBank::maxVoices] {
        { 0, 12, 24, -12, 36, 0, 12, 24 },  // Octaves
        { 0, 7, 12, 19, 24, 31, -12, -5 },  // Fifths
        { 0, 3, 7, 10, 12, 15, 19, 22 },    // Minor 7th
        { 0, 4, 7, 11, 14, 16, 19, 24 },    // Major 9th
        { 0, 5, 7, 12, 17, 19, 24, 29 },    // Suspended (sus4)
    };

    inline float hzToNote (float hz) { return 69.0f + 12.0f * std::log2 (jmax (1.0f, hz) / 440.0f); }
    inline bool targetsComb (int t) { return t == 0 || t == 2; }
    inline bool targetsDisp (int t) { return t == 1 || t == 2; }
}

//==============================================================================
HyperCombAudioProcessor::HyperCombAudioProcessor()
    : AudioProcessor (BusesProperties()
                          .withInput  ("Input",  AudioChannelSet::stereo(), true)
                          .withOutput ("Output", AudioChannelSet::stereo(), true)),
      apvts (*this, nullptr, "HyperCombState", createParameterLayout())
{
    namespace id = ParamIDs;
    pDispStages = param (id::dispStages); pDispFreq = param (id::dispFreq); pDispPinch = param (id::dispPinch); pDispMode = param (id::dispMode);
    pCombMode = param (id::combMode); pCombChord = param (id::combChord); pCombFreq = param (id::combFreq);
    pCombDetune = param (id::combDetune); pCombVoices = param (id::combVoices); pCombWidth = param (id::combWidth);
    pCombGlide = param (id::combGlide); pMidiLatch = param (id::midiLatch);
    pFbAmount = param (id::fbAmount); pFbPolarity = param (id::fbPolarity); pFbHiCut = param (id::fbHiCut);
    pFbLoCut = param (id::fbLoCut); pFbDrive = param (id::fbDrive); pFbShift = param (id::fbShift); pFbSat = param (id::fbSatType);
    pEnvAmount = param (id::envAmount); pEnvAttack = param (id::envAttack); pEnvRelease = param (id::envRelease); pEnvTarget = param (id::envTarget);
    pLfoRate = param (id::lfoRate); pLfoSync = param (id::lfoSync); pLfoDiv = param (id::lfoDiv); pLfoShape = param (id::lfoShape);
    pLfoDepth = param (id::lfoDepth); pLfoTarget = param (id::lfoTarget);
    pXyX = param (id::xyX); pXyY = param (id::xyY);
    pCrunch = param (id::crunch); pCrunchTilt = param (id::crunchTilt); pCombAmount = param (id::combAmount);
    pSubBypass = param (id::subBypass); pSubXover = param (id::subXover); pMix = param (id::mix); pOutGain = param (id::outGain);

    oversampler = std::make_unique<dsp::Oversampling<float>> (2, osFactorLog2,
                                                              dsp::Oversampling<float>::filterHalfBandFIREquiripple,
                                                              false, true /* integer latency */);
}

bool HyperCombAudioProcessor::isBusesLayoutSupported (const BusesLayout& layouts) const
{
    const auto out = layouts.getMainOutputChannelSet();
    if (out != AudioChannelSet::mono() && out != AudioChannelSet::stereo())
        return false;
    return layouts.getMainInputChannelSet() == out;
}

//==============================================================================
void HyperCombAudioProcessor::prepareToPlay (double sampleRate, int samplesPerBlock)
{
    currentSampleRate = sampleRate;
    maxSegment = jmax (controlChunk, samplesPerBlock);

    const dsp::ProcessSpec spec { sampleRate, (uint32) maxSegment, 2 };

    oversampler->reset();
    oversampler->initProcessing ((size_t) maxSegment);
    latencySamples = (int) std::lround (oversampler->getLatencyInSamples());
    setLatencySamples (latencySamples);

    disperser.prepare (sampleRate);
    comb.prepare (sampleRate * osFactor, controlChunk * osFactor);
    crunch.prepare (spec);
    limiter.prepare (sampleRate);
    envFollower.prepare (sampleRate);
    lfo.prepare (sampleRate);

    subLow.prepare (spec);  subLow.setType (dsp::LinkwitzRileyFilterType::lowpass);
    subHigh.prepare (spec); subHigh.setType (dsp::LinkwitzRileyFilterType::highpass);

    work.setSize (2, maxSegment, false, true, false);
    dryBuf.setSize (2, maxSegment, false, true, false);
    lowBuf.setSize (1, maxSegment, false, true, false);
    osDry.setSize (2, maxSegment * osFactor, false, true, false);

    latencyLineSize = latencySamples + 1;
    latencyLine.setSize (3, latencyLineSize, false, true, false);
    latencyLine.clear();
    latencyWrite = 0;

    chunkTargets.assign ((size_t) (maxSegment / controlChunk + 2), UltraCombBank::Targets {});

    mixSm.reset (sampleRate, 0.03);      mixSm.setCurrentAndTargetValue (pMix->load() * 0.01f);
    outGainSm.reset (sampleRate, 0.03);  outGainSm.setCurrentAndTargetValue (Decibels::decibelsToGain (pOutGain->load()));
    subAmtSm.reset (sampleRate, 0.03);   subAmtSm.setCurrentAndTargetValue (pSubBypass->load() > 0.5f ? 1.0f : 0.0f);
    combAmtSm.reset (sampleRate * osFactor, 0.03); combAmtSm.setCurrentAndTargetValue (pCombAmount->load() * 0.01f);
    subXoverSm.reset (sampleRate / controlChunk, 0.05); subXoverSm.setCurrentAndTargetValue (pSubXover->load());
    subLow.setCutoffFrequency (subXoverSm.getCurrentValue());
    subHigh.setCutoffFrequency (subXoverSm.getCurrentValue());

    resetDsp();
}

void HyperCombAudioProcessor::resetDsp()
{
    disperser.reset();
    comb.reset();
    crunch.reset();
    limiter.reset();
    envFollower.reset();
    oversampler->reset();
    subLow.reset();
    subHigh.reset();
    latencyLine.clear();
}

//==============================================================================
void HyperCombAudioProcessor::handleMidi (const MidiBuffer& midi)
{
    bool changed = false;

    for (const auto meta : midi)
    {
        const auto msg = meta.getMessage();
        if (msg.isNoteOn())
        {
            const int note = msg.getNoteNumber();
            bool found = false;
            for (int i = 0; i < numHeld; ++i)
                found |= (heldNotes[(size_t) i] == note);
            if (! found && numHeld < (int) heldNotes.size())
                heldNotes[(size_t) numHeld++] = note;
            changed = true;
        }
        else if (msg.isNoteOff())
        {
            const int note = msg.getNoteNumber();
            for (int i = 0; i < numHeld; ++i)
                if (heldNotes[(size_t) i] == note)
                {
                    heldNotes[(size_t) i] = heldNotes[(size_t) --numHeld];
                    break;
                }
            changed = true;
        }
        else if (msg.isAllNotesOff() || msg.isAllSoundOff())
        {
            numHeld = 0;
            changed = true;
        }
    }

    if (! changed)
        return;

    if (numHeld > 0)
    {
        // The held chord (sorted, lowest first) becomes the new comb tuning.
        std::array<int, 16> sorted = heldNotes;
        std::sort (sorted.begin(), sorted.begin() + numHeld);
        numChordNotes = jmin (numHeld, UltraCombBank::maxVoices);
        for (int i = 0; i < numChordNotes; ++i)
            chordNotes[(size_t) i] = sorted[(size_t) i];
    }
    else if (pMidiLatch->load() < 0.5f)
    {
        numChordNotes = 0; // latch off: fall back to the Hz knob when keys are released
    }

    midiCountForUi.store (numChordNotes, std::memory_order_relaxed);
}

void HyperCombAudioProcessor::computeVoiceNotes (std::array<float, UltraCombBank::maxVoices>& notes,
                                                 float baseNote, int mode, int chord) const
{
    const bool haveMidi = numChordNotes > 0;

    for (int v = 0; v < UltraCombBank::maxVoices; ++v)
    {
        switch (mode)
        {
            case 1: // Chord / Harmonic quantize: root is the knob, or the lowest MIDI note
            {
                const float root = haveMidi ? (float) chordNotes[0] : baseNote;
                notes[(size_t) v] = root + chordTables[jlimit (0, 4, chord)][v];
                break;
            }
            case 2: // MIDI notes: voices take the held notes, extra voices stack octaves above
                if (haveMidi)
                    notes[(size_t) v] = (float) chordNotes[(size_t) (v % numChordNotes)] + 12.0f * (float) (v / numChordNotes);
                else
                    notes[(size_t) v] = baseNote;
                break;
            default: // Free / Hz
                notes[(size_t) v] = baseNote;
                break;
        }
    }
}

//==============================================================================
void HyperCombAudioProcessor::processBlock (AudioBuffer<float>& buffer, MidiBuffer& midi)
{
    ScopedNoDenormals noDenormals;

    const int totalIn  = getTotalNumInputChannels();
    const int totalOut = getTotalNumOutputChannels();
    for (int c = totalIn; c < totalOut; ++c)
        buffer.clear (c, 0, buffer.getNumSamples());

    handleMidi (midi);

    // Transport snapshot for tempo-synced LFO.
    transportPlaying = false; hasPpq = false;
    if (auto* ph = getPlayHead())
        if (auto pos = ph->getPosition())
        {
            if (auto bpm = pos->getBpm()) blockBpm = jlimit (20.0, 999.0, *bpm);
            if (auto ppq = pos->getPpqPosition()) { blockPpq = *ppq; hasPpq = true; }
            transportPlaying = pos->getIsPlaying();
        }

    // Hosts may exceed the block size given to prepareToPlay: process in safe segments.
    const int total = buffer.getNumSamples();
    for (int start = 0; start < total; start += maxSegment)
        processSegment (buffer, start, jmin (maxSegment, total - start));
}

void HyperCombAudioProcessor::processSegment (AudioBuffer<float>& buffer, int start, int n)
{
    const int nCh = jmin (2, buffer.getNumChannels());
    if (nCh == 0 || n <= 0)
        return;

    // ---------------- parameter snapshot
    const int   dispStages = (int) pDispStages->load();
    const float dispFreq   = pDispFreq->load();
    const float dispPinch  = pDispPinch->load() * 0.01f;
    const auto  dispMode   = (PhaseDisperser::Mode) (int) pDispMode->load();
    const int   combMode   = (int) pCombMode->load();
    const int   combChord  = (int) pCombChord->load();
    const float baseNote   = hzToNote (pCombFreq->load());
    const float detune     = pCombDetune->load();
    const int   voices     = (int) pCombVoices->load();
    const float width      = pCombWidth->load() * 0.01f;
    const float glide      = pCombGlide->load();
    const float fb         = pFbAmount->load() * 0.01f;
    const bool  negative   = pFbPolarity->load() > 0.5f;
    const float envAmt     = pEnvAmount->load() * 0.01f;
    const int   envTarget  = (int) pEnvTarget->load();
    const float lfoRate    = pLfoRate->load();
    const bool  lfoSync    = pLfoSync->load() > 0.5f;
    const int   lfoDiv     = jlimit (0, (int) std::size (ParamChoices::lfoDivBeats) - 1, (int) pLfoDiv->load());
    const auto  lfoShape   = (MultiShapeLfo::Shape) (int) pLfoShape->load();
    const float lfoDepth   = pLfoDepth->load() * 0.01f;
    const int   lfoTarget  = (int) pLfoTarget->load();
    const float xyX        = pXyX->load();
    const float xyY        = pXyY->load();

    envFollower.setTimes (pEnvAttack->load(), pEnvRelease->load());
    crunch.setParameters (pCrunch->load() * 0.01f, pCrunchTilt->load() * 0.01f);
    mixSm.setTargetValue (pMix->load() * 0.01f);
    outGainSm.setTargetValue (Decibels::decibelsToGain (pOutGain->load()));
    subAmtSm.setTargetValue (pSubBypass->load() > 0.5f ? 1.0f : 0.0f);
    combAmtSm.setTargetValue (pCombAmount->load() * 0.01f);
    subXoverSm.setTargetValue (pSubXover->load());

    // XY macros: X = pitch offset (+/-24 st) and unison spread; Y = feedback and disperser pinch.
    const float xyPitch  = (xyX - 0.5f) * 48.0f;
    const float xySpread = 0.25f + 1.5f * xyX;
    const float fbEff    = jlimit (0.0f, 1.0f, fb + (xyY - 0.5f) * 0.6f);
    const float pinchEff = jlimit (0.0f, 1.0f, dispPinch + (xyY - 0.5f) * 0.8f);

    std::array<float, UltraCombBank::maxVoices> voiceNotes {};
    computeVoiceNotes (voiceNotes, baseNote, combMode, combChord);
    activeVoicesForUi.store (voices, std::memory_order_relaxed);

    // ---------------- copy input, sub crossover split
    for (int c = 0; c < nCh; ++c)
        work.copyFrom (c, 0, buffer, c, start, n);

    {
        auto* lowOut = lowBuf.getWritePointer (0);
        for (int i = 0; i < n; ++i)
        {
            if ((i % controlChunk) == 0)
            {
                subXoverSm.skip (1);
                const float xo = subXoverSm.getCurrentValue();
                subLow.setCutoffFrequency (xo);
                subHigh.setCutoffFrequency (xo);
            }

            const float sa = subAmtSm.getNextValue();
            float lowMono = 0.0f;
            for (int c = 0; c < nCh; ++c)
            {
                const float x = work.getSample (c, i);
                const float lo = subLow.processSample (c, x);
                const float hi = subHigh.processSample (c, x);
                lowMono += lo;
                // Dry reference: LR4 low+high is an all-pass, so dry/wet blends stay phase coherent.
                dryBuf.setSample (c, i, x + sa * (lo + hi - x));
                work.setSample (c, i, x + sa * (hi - x));
            }
            lowOut[i] = sa * lowMono / (float) nCh; // mono-safe sub
        }
    }

    // ---------------- control-rate modulation + disperser (base rate)
    const int numChunks = (n + controlChunk - 1) / controlChunk;
    float* chans[2] { work.getWritePointer (0), work.getWritePointer (nCh > 1 ? 1 : 0) };
    float lastEnv = 0.0f, lastLfo = 0.0f;

    for (int k = 0; k < numChunks; ++k)
    {
        const int off = k * controlChunk;
        const int len = jmin (controlChunk, n - off);

        // Envelope follower on the (pre-FX) input, mono.
        {
            float mono[controlChunk];
            for (int i = 0; i < len; ++i)
            {
                float s = 0.0f;
                for (int c = 0; c < nCh; ++c) s += buffer.getSample (c, start + off + i);
                mono[i] = s / (float) nCh;
            }
            envFollower.process (mono, len);
        }
        const float envV = envFollower.getValue();

        // LFO
        const double beats = ParamChoices::lfoDivBeats[lfoDiv];
        if (lfoSync)
        {
            if (transportPlaying && hasPpq)
                lfo.setFromBeats (blockPpq + (double) (start + off) / currentSampleRate * blockBpm / 60.0, beats);
            else
                lfo.advanceAtTempo (blockBpm, beats, len);
        }
        else
        {
            lfo.advanceFree (lfoRate, len);
        }
        const float lfoV = lfo.getValue (lfoShape);
        lastEnv = envV; lastLfo = lfoV;

        // Modulation routing.
        const float combModSemis = (targetsComb (envTarget) ? envAmt * envV * 24.0f : 0.0f)
                                 + (targetsComb (lfoTarget) ? lfoDepth * lfoV * 12.0f : 0.0f)
                                 + xyPitch;
        const float dispModOct   = (targetsDisp (envTarget) ? envAmt * envV * 4.0f : 0.0f)
                                 + (targetsDisp (lfoTarget) ? lfoDepth * lfoV * 3.0f : 0.0f);

        disperser.setTargets (dispFreq * std::exp2 (dispModOct), pinchEff, dispStages, dispMode);
        disperser.process (chans, nCh, len);

        auto& t = chunkTargets[(size_t) k];
        t.noteSemis = voiceNotes;
        t.numVoices = voices;
        t.detuneCents = detune * xySpread;
        t.width = width;
        t.pitchModSemis = combModSemis;
        t.feedback = fbEff;
        t.negative = negative;
        t.hiCutHz = pFbHiCut->load();
        t.loCutHz = pFbLoCut->load();
        t.driveDb = pFbDrive->load();
        t.shiftHz = pFbShift->load();
        t.algebraic = pFbSat->load() > 0.5f;
        t.glideMs = glide;

        chans[0] += len;
        if (nCh > 1) chans[1] += len;
    }

    envForUi.store (lastEnv, std::memory_order_relaxed);
    lfoForUi.store (lastLfo, std::memory_order_relaxed);

    // ---------------- 2x oversampled Ultra-Comb bank
    {
        dsp::AudioBlock<float> block (work.getArrayOfWritePointers(), (size_t) nCh, 0, (size_t) n);
        auto osBlock = oversampler->processSamplesUp (block);
        const int osN = (int) osBlock.getNumSamples();
        const int osChunk = controlChunk * osFactor;

        for (int c = 0; c < nCh; ++c)
            osDry.copyFrom (c, 0, osBlock.getChannelPointer ((size_t) c), osN);

        for (int k = 0; k * osChunk < osN; ++k)
        {
            const int off = k * osChunk;
            const int len = jmin (osChunk, osN - off);
            float* p[2] { osBlock.getChannelPointer (0) + off,
                          osBlock.getChannelPointer (nCh > 1 ? 1 : 0) + off };
            comb.setTargets (chunkTargets[(size_t) jmin (k, numChunks - 1)]);
            comb.process (p, nCh, len);
        }

        // Comb amount blend + gentle wet soft-clip, still at the oversampled rate.
        for (int i = 0; i < osN; ++i)
        {
            const float amt = combAmtSm.getNextValue();
            for (int c = 0; c < nCh; ++c)
            {
                float* d = osBlock.getChannelPointer ((size_t) c);
                const float dry = osDry.getSample (c, i);
                const float w = dry + amt * (d[i] - dry);
                d[i] = 2.0f * LoopDSP::fastTanh (0.5f * w);
            }
        }

        oversampler->processSamplesDown (block);
    }

    // ---------------- Hyper Crunch (OTT-style)
    crunch.process (work, n);

    // ---------------- latency-align dry + sub, mix, gain
    for (int i = 0; i < n; ++i)
    {
        float dry[2], low;
        if (latencySamples > 0)
        {
            const int r = (latencyWrite + 1) % latencyLineSize; // oldest sample = latencySamples ago
            for (int c = 0; c < nCh; ++c)
            {
                latencyLine.setSample (c, latencyWrite, dryBuf.getSample (c, i));
                dry[c] = latencyLine.getSample (c, r);
            }
            latencyLine.setSample (2, latencyWrite, lowBuf.getSample (0, i));
            low = latencyLine.getSample (2, r);
            latencyWrite = r;
        }
        else
        {
            for (int c = 0; c < nCh; ++c) dry[c] = dryBuf.getSample (c, i);
            low = lowBuf.getSample (0, i);
        }

        const float m = mixSm.getNextValue();
        const float g = outGainSm.getNextValue();
        for (int c = 0; c < nCh; ++c)
        {
            const float wet = work.getSample (c, i) + low;
            buffer.setSample (c, start + i, (dry[c] + m * (wet - dry[c])) * g);
        }
    }

    // ---------------- hard safety limiter (+ NaN guard)
    AudioBuffer<float> outView (buffer.getArrayOfWritePointers(), nCh, start, n);
    if (limiter.process (outView, n))
        resetDsp();

    spectrumFifo.push (outView.getReadPointer (0), outView.getReadPointer (nCh > 1 ? 1 : 0), n);
}

//==============================================================================
int HyperCombAudioProcessor::getNumPrograms() { return (int) Presets::getFactoryPresets().size(); }

const String HyperCombAudioProcessor::getProgramName (int index)
{
    const auto& p = Presets::getFactoryPresets();
    return isPositiveAndBelow (index, (int) p.size()) ? String (p[(size_t) index].name) : String();
}

void HyperCombAudioProcessor::setCurrentProgram (int index)
{
    const auto& presets = Presets::getFactoryPresets();
    if (! isPositiveAndBelow (index, (int) presets.size()))
        return;

    currentProgram = index;

    // Reset everything to defaults first, then apply the preset's values.
    for (auto* p : getParameters())
        if (auto* rp = dynamic_cast<RangedAudioParameter*> (p))
            if (rp->getParameterID() != ParamIDs::xyX && rp->getParameterID() != ParamIDs::xyY)
                rp->setValueNotifyingHost (rp->getDefaultValue());

    for (const auto& [id, value] : presets[(size_t) index].values)
        if (auto* rp = apvts.getParameter (id))
            rp->setValueNotifyingHost (rp->convertTo0to1 (value));

    // Centre the XY macros so the preset sounds as designed.
    for (auto* id : { ParamIDs::xyX, ParamIDs::xyY })
        if (auto* rp = apvts.getParameter (id))
            rp->setValueNotifyingHost (0.5f);
}

void HyperCombAudioProcessor::getStateInformation (MemoryBlock& destData)
{
    auto state = apvts.copyState();
    state.setProperty ("program", currentProgram, nullptr);
    if (auto xml = state.createXml())
        copyXmlToBinary (*xml, destData);
}

void HyperCombAudioProcessor::setStateInformation (const void* data, int sizeInBytes)
{
    if (auto xml = getXmlFromBinary (data, sizeInBytes))
        if (xml->hasTagName (apvts.state.getType()))
        {
            auto tree = ValueTree::fromXml (*xml);
            currentProgram = (int) tree.getProperty ("program", 0);
            apvts.replaceState (tree);
        }
}

AudioProcessorEditor* HyperCombAudioProcessor::createEditor()
{
    return new HyperCombAudioProcessorEditor (*this);
}

AudioProcessor* JUCE_CALLTYPE createPluginFilter()
{
    return new HyperCombAudioProcessor();
}
