#pragma once

#include "Audio/SampleSliceBuffer.h"
#include "DSP/TransientSliceEngine.h"
#include "Export/WavBatchExporter.h"

#include <juce_audio_processors/juce_audio_processors.h>

#include <mutex>
#include <vector>

namespace ParamIDs
{
    inline constexpr const char* threshold = "thresholdOn";
    inline constexpr const char* floor     = "silenceFloor";
    inline constexpr const char* hold      = "holdTime";
    inline constexpr const char* preRoll   = "preRoll";
    inline constexpr const char* minLength = "minLength";
    inline constexpr const char* autoFade  = "autoFade";
    inline constexpr const char* armed     = "armed";
}

/** Non-parameter UI state stored inside the APVTS tree (saved with the session). */
namespace UiStateIDs
{
    inline const juce::Identifier node        { "UIState" };
    inline const juce::Identifier exportDir   { "exportFolder" };
    inline const juce::Identifier prefix      { "prefix" };
    inline const juce::Identifier category    { "category" };
    inline const juce::Identifier customTag   { "customTag" };
    inline const juce::Identifier includeBpm  { "includeBpm" };
    inline const juce::Identifier includeKey  { "includeKey" };
    inline const juce::Identifier digits      { "digits" };
    inline const juce::Identifier bitDepth    { "bitDepth" };   // 0 = 24-bit, 1 = 32-bit float
    inline const juce::Identifier editorW     { "editorWidth" };
    inline const juce::Identifier editorH     { "editorHeight" };
}

//==============================================================================
class JamSlicerAudioProcessor final : public juce::AudioProcessor,
                                      public juce::ChangeBroadcaster,   // "slice list changed" (async, message thread)
                                      private juce::Timer
{
public:
    JamSlicerAudioProcessor();
    ~JamSlicerAudioProcessor() override;

    //==============================================================================
    void prepareToPlay (double sampleRate, int samplesPerBlock) override;
    void releaseResources() override;
    bool isBusesLayoutSupported (const BusesLayout& layouts) const override;
    void processBlock (juce::AudioBuffer<float>&, juce::MidiBuffer&) override;
    using AudioProcessor::processBlock;

    //==============================================================================
    juce::AudioProcessorEditor* createEditor() override;
    bool hasEditor() const override                     { return true; }

    const juce::String getName() const override         { return JucePlugin_Name; }
    bool acceptsMidi() const override                   { return false; }
    bool producesMidi() const override                  { return false; }
    bool isMidiEffect() const override                  { return false; }
    double getTailLengthSeconds() const override        { return 0.0; }

    int getNumPrograms() override                       { return 1; }
    int getCurrentProgram() override                    { return 0; }
    void setCurrentProgram (int) override               {}
    const juce::String getProgramName (int) override    { return {}; }
    void changeProgramName (int, const juce::String&) override {}

    void getStateInformation (juce::MemoryBlock& destData) override;
    void setStateInformation (const void* data, int sizeInBytes) override;

    //==============================================================================
    // Slice library (message thread)
    std::vector<jamslicer::SampleSlicePtr> getSlices() const;
    void removeSlices (const std::vector<int>& ids);
    void clearSlices();

    // Audition voice (message thread)
    void startPreview (int sliceId);
    void stopPreview();
    int  getPreviewingSliceId() const noexcept          { return previewPlayingId.load(); }

    double getHostBpm() const noexcept                  { return hostBpm.load(); }
    juce::ValueTree getUiState();

    jamslicer::TransientSliceEngine& getEngine() noexcept   { return engine; }
    jamslicer::WavBatchExporter&     getExporter() noexcept { return exporter; }

    juce::AudioProcessorValueTreeState apvts;

private:
    static juce::AudioProcessorValueTreeState::ParameterLayout createParameterLayout();

    void addSliceFromWorker (jamslicer::SampleSlicePtr);
    void renderPreview (juce::AudioBuffer<float>&, int numSamples) noexcept;
    void timerCallback() override;   // releases audition buffers the audio thread no longer uses

    //==============================================================================
    class SliceWorker final : public juce::Thread
    {
    public:
        explicit SliceWorker (JamSlicerAudioProcessor& p) : juce::Thread ("JamSlicer Slice Worker"), owner (p) {}
        void run() override;
    private:
        JamSlicerAudioProcessor& owner;
    };

    jamslicer::TransientSliceEngine engine;
    jamslicer::WavBatchExporter exporter;
    SliceWorker worker { *this };

    std::atomic<float>* thresholdParam = nullptr;
    std::atomic<float>* floorParam     = nullptr;
    std::atomic<float>* holdParam      = nullptr;
    std::atomic<float>* preRollParam   = nullptr;
    std::atomic<float>* minLengthParam = nullptr;
    std::atomic<float>* autoFadeParam  = nullptr;
    std::atomic<float>* armedParam     = nullptr;

    std::atomic<double> hostBpm { 0.0 };
    std::atomic<double> currentSampleRate { 44100.0 };

    // --- slice library ---
    mutable std::mutex sliceMutex;
    std::vector<jamslicer::SampleSlicePtr> slices;
    int nextSliceId = 1;
    int captureCounter = 0;

    // --- audition voice ---
    // The message thread owns the shared_ptrs (previewRetained); the audio thread only ever sees a raw
    // pointer. A retired buffer is freed only after two complete audio blocks have started since it
    // was retired, so the audio thread can never be reading it.
    std::atomic<const jamslicer::SampleSlice*> previewRequest { nullptr };
    std::atomic<uint32_t> previewRequestGen { 0 };
    std::atomic<int>      previewPlayingId { -1 };
    std::atomic<uint64_t> audioBlockCounter { 0 };

    const jamslicer::SampleSlice* previewCurrent = nullptr;   // audio thread only
    uint32_t previewSeenGen = 0;                              // audio thread only
    double   previewPos = 0.0;                                // audio thread only

    struct Retained { jamslicer::SampleSlicePtr slice; uint64_t retiredAtBlock; bool active; };
    std::vector<Retained> previewRetained;                     // message thread only

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (JamSlicerAudioProcessor)
};
