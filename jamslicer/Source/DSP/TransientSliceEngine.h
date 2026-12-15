#pragma once

#include "Audio/SampleSliceBuffer.h"

#include <juce_audio_basics/juce_audio_basics.h>

#include <array>
#include <atomic>
#include <functional>
#include <mutex>

namespace jamslicer
{

/** Parameter snapshot handed to the engine once per block (read from APVTS atomics). */
struct EngineParameters
{
    float thresholdDb  = -24.0f;   // trigger on
    float floorDb      = -50.0f;   // gate off
    float holdMs       = 150.0f;   // time below floor before the slice closes
    float preRollMs    = 10.0f;    // look-back into the ring buffer
    float minLengthMs  = 80.0f;    // discard shorter slices
    bool  armed        = false;
};

/** A finished slice as seen by the audio thread: just absolute ring indices. */
struct SliceEvent
{
    int64_t start = 0;      // absolute sample index (includes pre-roll)
    int64_t trigger = 0;    // absolute index where the threshold was crossed
    int64_t end = 0;        // absolute sample index (exclusive)
    double  bpm = 0.0;      // host tempo at trigger time (0 = unknown)
};

//==============================================================================
/**
    Real-time transient / silence based slicer.

    Audio thread  : process()      - writes the ring, runs detection, pushes SliceEvents
                                     into a lock-free AbstractFifo. No locks, no allocation.
    Worker thread : drainEvents()  - pops events, copies audio out of the ring, applies
                                     zero-crossing snapping + cosine fades, analyses the
                                     slice (peak, RMS, YIN pitch) and hands it on.
*/
class TransientSliceEngine
{
public:
    static constexpr int ringSeconds    = 60;
    static constexpr int eventQueueSize = 128;
    static constexpr int vizPoints      = 512;   // ~4 s of history in the visualiser
    static constexpr double vizSeconds  = 4.0;

    TransientSliceEngine();

    /** Host thread (prepareToPlay). Allocates everything the audio thread will need. */
    void prepare (double sampleRate, int maximumBlockSize, int numChannels);

    /** Audio thread. `buffer` is only read - the signal is never modified. */
    void process (const juce::AudioBuffer<float>& buffer, int numSamples,
                  const EngineParameters& params, double hostBpm) noexcept;

    /** Worker thread. Converts all pending events into finished slices. Returns how many were produced. */
    int drainEvents (bool autoFadeAndZeroCross, const std::function<void (SampleSlicePtr)>& onSliceReady);

    //==============================================================================
    // Visualiser access (any thread, lock-free)
    int   getVizWriteIndex() const noexcept                { return vizWriteIndex.load (std::memory_order_acquire); }
    float getVizLevel (int index) const noexcept           { return vizLevels[(size_t) (index & (vizPoints - 1))].load (std::memory_order_relaxed); }
    bool  getVizRecording (int index) const noexcept       { return vizStates[(size_t) (index & (vizPoints - 1))].load (std::memory_order_relaxed) != 0; }
    bool  isRecording() const noexcept                     { return recordingFlag.load (std::memory_order_relaxed); }
    float getDetectorLevelDb() const noexcept              { return detectorDb.load (std::memory_order_relaxed); }
    int   getNumDroppedSlices() const noexcept             { return droppedSlices.load (std::memory_order_relaxed); }
    double getSampleRate() const noexcept                  { return currentSampleRate.load (std::memory_order_relaxed); }

    //==============================================================================
    // Analysis helpers (public for testing)
    static float detectPitchYin (const float* samples, int numSamples, double sampleRate, float& confidence);
    static juce::String midiNoteToName (int midiNote, bool includeOctave);

private:
    enum class State { idle, recording };

    void closeSlice (int64_t endIndex, int64_t writtenEnd, const EngineParameters&) noexcept;
    void pushEvent (const SliceEvent&) noexcept;
    bool popEvent (SliceEvent&) noexcept;

    SampleSlicePtr buildSlice (const SliceEvent&, bool autoFade);

    CircularAudioBuffer ring;

    juce::AbstractFifo eventFifo { eventQueueSize };
    std::array<SliceEvent, eventQueueSize> eventStorage {};

    std::mutex workerMutex;   // excludes drainEvents() from prepare(); never taken by the audio thread

    // --- detector state (audio thread only) ---
    State   state = State::idle;
    int64_t sliceStart = 0, sliceTrigger = 0, lastAboveFloor = 0;
    int64_t samplesBelowFloor = 0;
    double  sliceBpm = 0.0;
    float   envFast = 0.0f, envHf = 0.0f;
    float   hpState = 0.0f, hpPrevIn = 0.0f;
    float   atkCoef = 0.0f, relCoef = 0.0f, hpCoef = 0.0f;
    int     vizDecimation = 1, vizCounter = 0;
    float   vizPeak = 0.0f;
    bool    vizRecordedThisPoint = false;

    std::atomic<double> currentSampleRate { 44100.0 };

    // --- lock-free outputs ---
    std::array<std::atomic<float>,   vizPoints> vizLevels;
    std::array<std::atomic<uint8_t>, vizPoints> vizStates;
    std::atomic<int>   vizWriteIndex { 0 };
    std::atomic<bool>  recordingFlag { false };
    std::atomic<float> detectorDb { -100.0f };
    std::atomic<int>   droppedSlices { 0 };

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (TransientSliceEngine)
};

} // namespace jamslicer
