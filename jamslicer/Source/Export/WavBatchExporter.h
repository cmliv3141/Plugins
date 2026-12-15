#pragma once

#include "Audio/SampleSliceBuffer.h"

#include <juce_audio_formats/juce_audio_formats.h>

#include <functional>
#include <vector>

namespace jamslicer
{

//==============================================================================
/** Builds file names like  Bass_Growl_140BPM_F#_001  from the bottom-bar template. */
struct NamingTemplate
{
    juce::String prefix { "Bass" };
    juce::String category { "Growl" };   // empty = no category token
    bool includeBpm = true;
    bool includeKey = true;
    int  digits = 3;                     // 0 = no auto-increment

    /** bpm <= 0 or an empty key simply drops that token. */
    juce::String build (double bpm, const juce::String& key, int index) const;

    /** Removes characters that are illegal in file names on any platform. */
    static juce::String sanitise (const juce::String& name);
};

//==============================================================================
enum class WavBitDepth { int24, float32 };

struct ExportItem
{
    SampleSlicePtr slice;
    juce::String   fileName;   // without extension
    juce::String   category;
};

struct ExportResult
{
    juce::File        folder;
    juce::Array<juce::File> written;
    juce::StringArray errors;
};

//==============================================================================
/**
    Writes slices to WAV files on a background thread (never the audio or message thread).
    Files are never overwritten - a numeric suffix is added instead.
*/
class WavBatchExporter
{
public:
    WavBatchExporter();
    ~WavBatchExporter();

    /** Starts an export. `onComplete` is called on the message thread. Returns false if busy. */
    bool exportAsync (std::vector<ExportItem> items, juce::File folder, WavBitDepth depth,
                      std::function<void (const ExportResult&)> onComplete);

    bool isBusy() const noexcept   { return busy.load(); }

    /** Synchronous single-file write (used for drag-and-drop temp files). */
    static bool writeSliceToFile (const SampleSlice& slice, const juce::File& file, WavBitDepth depth,
                                  const juce::String& title, const juce::String& category,
                                  juce::String& errorMessage);

    /** "name.wav", or "name_2.wav", "name_3.wav"... if it exists. */
    static juce::File uniqueFileFor (const juce::File& folder, const juce::String& baseName);

private:
    juce::ThreadPool pool { juce::ThreadPoolOptions{}.withThreadName ("JamSlicer Export").withNumberOfThreads (1) };
    std::atomic<bool> busy { false };

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (WavBatchExporter)
};

} // namespace jamslicer
