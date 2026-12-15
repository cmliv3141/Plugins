#pragma once

#include <juce_audio_processors/juce_audio_processors.h>
#include <juce_dsp/juce_dsp.h>

#include "Parameters.h"
#include "DSP/PhaseDisperser.h"
#include "DSP/UltraCombBank.h"
#include "DSP/ModEngine.h"
#include "DSP/HyperCrunch.h"
#include "DSP/SpectrumFifo.h"

//==============================================================================
/**
    HyperComb signal flow (per block, split into 32-sample control chunks):

      in ──┬─────────────────────────────── dry (latency matched) ───────────┐
           │                                                                 │
           └─ Sub crossover (LR4) ─ low ─ mono ─ (latency matched) ──┐        │
                     │                                                │        │
                    high ─ Phase Disperser ─ 2x OS ─ Ultra-Comb ──────┤        │
                                              (Feedback Loop Shaper)  │        │
                                                     ─ 1x ─ Hyper Crunch ─ + ─ Dry/Wet ─ Gain ─ Limiter ─ out
*/
class HyperCombAudioProcessor : public juce::AudioProcessor
{
public:
    HyperCombAudioProcessor();
    ~HyperCombAudioProcessor() override = default;

    void prepareToPlay (double sampleRate, int samplesPerBlock) override;
    void releaseResources() override {}
    bool isBusesLayoutSupported (const BusesLayout& layouts) const override;
    void processBlock (juce::AudioBuffer<float>&, juce::MidiBuffer&) override;
    using AudioProcessor::processBlock;

    juce::AudioProcessorEditor* createEditor() override;
    bool hasEditor() const override { return true; }

    const juce::String getName() const override { return JucePlugin_Name; }
    bool acceptsMidi() const override { return true; }
    bool producesMidi() const override { return false; }
    bool isMidiEffect() const override { return false; }
    double getTailLengthSeconds() const override { return 4.0; }

    int getNumPrograms() override;
    int getCurrentProgram() override { return currentProgram; }
    void setCurrentProgram (int index) override;
    const juce::String getProgramName (int index) override;
    void changeProgramName (int, const juce::String&) override {}

    void getStateInformation (juce::MemoryBlock& destData) override;
    void setStateInformation (const void* data, int sizeInBytes) override;

    //==========================================================================
    juce::AudioProcessorValueTreeState apvts;
    SpectrumFifo spectrumFifo;

    float getCombVoiceFrequency (int v) const noexcept { return comb.getVoiceFrequency (v); }
    int   getActiveCombVoices() const noexcept         { return activeVoicesForUi.load (std::memory_order_relaxed); }
    float getEnvelopeValue() const noexcept           { return envForUi.load (std::memory_order_relaxed); }
    float getLfoValue() const noexcept                { return lfoForUi.load (std::memory_order_relaxed); }
    int   getHeldMidiNoteCount() const noexcept       { return midiCountForUi.load (std::memory_order_relaxed); }

private:
    static constexpr int controlChunk = 32;  // base-rate samples per modulation update
    static constexpr int osFactorLog2 = 1;   // 2x oversampling around the comb bank
    static constexpr int osFactor = 1 << osFactorLog2;

    void processSegment (juce::AudioBuffer<float>& buffer, int start, int n);
    void handleMidi (const juce::MidiBuffer& midi);
    void computeVoiceNotes (std::array<float, UltraCombBank::maxVoices>& notes, float baseNote, int mode, int chord) const;
    void resetDsp();

    // DSP modules
    PhaseDisperser disperser;
    UltraCombBank comb;
    HyperCrunch crunch;
    SafetyLimiter limiter;
    EnvelopeFollower envFollower;
    MultiShapeLfo lfo;
    std::unique_ptr<juce::dsp::Oversampling<float>> oversampler;
    juce::dsp::LinkwitzRileyFilter<float> subLow, subHigh;

    // Pre-allocated work buffers
    juce::AudioBuffer<float> work, dryBuf, lowBuf, osDry;
    juce::AudioBuffer<float> latencyLine; // [dry L, dry R, low] circular
    int latencyWrite = 0, latencySamples = 0, latencyLineSize = 1;
    std::vector<UltraCombBank::Targets> chunkTargets;
    int maxSegment = 512;
    double currentSampleRate = 44100.0;

    // Smoothed global controls
    juce::SmoothedValue<float> mixSm, outGainSm, subAmtSm, combAmtSm;
    juce::SmoothedValue<float, juce::ValueSmoothingTypes::Multiplicative> subXoverSm { 120.0f };

    // MIDI note state
    std::array<int, 16> heldNotes {};
    int numHeld = 0;
    std::array<int, UltraCombBank::maxVoices> chordNotes {};
    int numChordNotes = 0;

    // Transport info for LFO sync (per block)
    double blockPpq = 0.0, blockBpm = 120.0;
    bool transportPlaying = false, hasPpq = false;

    int currentProgram = 0;

    std::atomic<int> activeVoicesForUi { 4 }, midiCountForUi { 0 };
    std::atomic<float> envForUi { 0.0f }, lfoForUi { 0.0f };

    // Cached parameter pointers
    std::atomic<float>* param (const char* id) const { return apvts.getRawParameterValue (id); }

    std::atomic<float> *pDispStages, *pDispFreq, *pDispPinch, *pDispMode,
                       *pCombMode, *pCombChord, *pCombFreq, *pCombDetune, *pCombVoices, *pCombWidth, *pCombGlide, *pMidiLatch,
                       *pFbAmount, *pFbPolarity, *pFbHiCut, *pFbLoCut, *pFbDrive, *pFbShift, *pFbSat,
                       *pEnvAmount, *pEnvAttack, *pEnvRelease, *pEnvTarget,
                       *pLfoRate, *pLfoSync, *pLfoDiv, *pLfoShape, *pLfoDepth, *pLfoTarget,
                       *pXyX, *pXyY,
                       *pCrunch, *pCrunchTilt, *pCombAmount, *pSubBypass, *pSubXover, *pMix, *pOutGain;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (HyperCombAudioProcessor)
};
