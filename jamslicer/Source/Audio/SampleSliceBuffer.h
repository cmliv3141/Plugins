#pragma once

#include <juce_audio_basics/juce_audio_basics.h>
#include <juce_core/juce_core.h>

#include <array>
#include <atomic>
#include <cstdint>
#include <memory>
#include <mutex>
#include <vector>

namespace jamslicer
{

//==============================================================================
/** A captured, finished slice. Created on the worker thread, then immutable apart
    from the UI-owned fields (name / checked), which are only touched on the
    message thread after the slice has been published.
*/
struct SampleSlice
{
    static constexpr int thumbnailPoints = 256;

    int                       id = 0;               // unique, monotonically increasing
    int                       captureIndex = 0;     // 1-based number shown in the table
    juce::AudioBuffer<float>  audio;                // the slice itself (already faded / zero-crossed)
    double                    sampleRate = 44100.0;
    float                     peak = 0.0f;          // linear
    float                     rms = 0.0f;           // linear
    double                    durationMs = 0.0;
    juce::Time                timestamp;
    double                    hostBpm = 0.0;        // 0 = unknown
    float                     pitchHz = 0.0f;       // 0 = unpitched / undetected
    juce::String              noteName;             // e.g. "F#1", empty when undetected
    juce::String              keyName;              // e.g. "F#",  empty when undetected
    int                       midiNote = -1;

    // min/max pairs for drawing the thumbnail (mono, peak-normalised -1..1)
    std::array<float, thumbnailPoints> thumbMin {};
    std::array<float, thumbnailPoints> thumbMax {};

    // --- UI owned (message thread only) ---
    juce::String customName;
    bool         checked = false;
    juce::File   dragFile;        // cached WAV written for drag-and-drop
    juce::String dragFileName;    // customName the cached file was written with
};

using SampleSlicePtr = std::shared_ptr<SampleSlice>;

//==============================================================================
/** Pre-allocated multichannel circular buffer.

    One writer (audio thread), one reader (worker thread). Samples are addressed by an
    absolute 64-bit sample index (total samples written since prepare). The audio thread
    never allocates or locks. Re-allocation happens only in prepare(), which the host
    never calls concurrently with processBlock; the worker is excluded with a mutex
    that the audio thread never touches.
*/
class CircularAudioBuffer
{
public:
    /** Message / host thread. Grows the storage if required (never on the audio thread). */
    void prepare (int numChannelsToUse, int capacitySamples)
    {
        const std::scoped_lock lock (readerMutex);

        if (numChannelsToUse > storage.getNumChannels() || capacitySamples > storage.getNumSamples())
            storage.setSize (juce::jmax (numChannelsToUse, storage.getNumChannels()),
                             juce::jmax (capacitySamples, storage.getNumSamples()),
                             false, true, false);

        numChannels = numChannelsToUse;
        capacity    = capacitySamples;
        storage.clear();
        totalWritten.store (0, std::memory_order_release);
    }

    /** Audio thread: lock-free, allocation-free. */
    void write (const juce::AudioBuffer<float>& source, int numSamples) noexcept
    {
        const auto srcChans = source.getNumChannels();

        if (capacity <= 0 || numSamples <= 0 || srcChans <= 0)
            return;

        jassert (numSamples <= capacity);
        numSamples = juce::jmin (numSamples, capacity);

        const auto written  = totalWritten.load (std::memory_order_relaxed);
        const auto startPos = (int) (written % capacity);
        const auto first    = juce::jmin (numSamples, capacity - startPos);
        const auto second   = numSamples - first;

        for (int ch = 0; ch < numChannels; ++ch)
        {
            // Mono input -> duplicate into every ring channel
            const auto* src = source.getReadPointer (juce::jmin (ch, srcChans - 1));
            auto* dst = storage.getWritePointer (ch);

            std::copy (src, src + first, dst + startPos);

            if (second > 0)
                std::copy (src + first, src + numSamples, dst);
        }

        totalWritten.store (written + numSamples, std::memory_order_release);
    }

    /** Worker thread. Copies [start, end) into dest (resized here - not on the audio thread).
        Returns false if part of the range was already overwritten or not yet written.
    */
    bool read (int64_t start, int64_t end, juce::AudioBuffer<float>& dest) const
    {
        const std::scoped_lock lock (readerMutex);

        const auto len = end - start;

        if (capacity <= 0 || len <= 0 || len > capacity)
            return false;

        const auto before = totalWritten.load (std::memory_order_acquire);

        if (end > before || start < before - capacity)
            return false;

        dest.setSize (numChannels, (int) len, false, false, false);

        const auto startPos = (int) (start % capacity);
        const auto first    = (int) juce::jmin<int64_t> (len, capacity - startPos);
        const auto second   = (int) len - first;

        for (int ch = 0; ch < numChannels; ++ch)
        {
            const auto* src = storage.getReadPointer (ch);
            auto* dst = dest.getWritePointer (ch);

            std::copy (src + startPos, src + startPos + first, dst);

            if (second > 0)
                std::copy (src, src + second, dst + first);
        }

        // If the writer lapped us while copying, the data is torn - reject it.
        const auto after = totalWritten.load (std::memory_order_acquire);
        return start >= after - capacity;
    }

    int64_t getTotalWritten() const noexcept   { return totalWritten.load (std::memory_order_acquire); }
    int     getCapacity() const noexcept       { return capacity; }
    int     getNumChannels() const noexcept    { return numChannels; }

private:
    juce::AudioBuffer<float> storage;
    int numChannels = 2;
    int capacity = 0;
    std::atomic<int64_t> totalWritten { 0 };
    mutable std::mutex readerMutex;
};

} // namespace jamslicer
