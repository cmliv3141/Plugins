#include "Export/WavBatchExporter.h"

#include <juce_events/juce_events.h>

namespace jamslicer
{

//==============================================================================
juce::String NamingTemplate::sanitise (const juce::String& name)
{
    // Only strip what is illegal on Windows / macOS; '#' (as in F#) is kept.
    juce::String s;
    for (auto c : name.trim())
        if (c >= 32 && ! juce::String ("\\/:*?\"<>|").containsChar (c))
            s += juce::String::charToString (c);

    s = s.replaceCharacter (' ', '_').substring (0, 120);

    while (s.contains ("__"))
        s = s.replace ("__", "_");

    return s.trimCharactersAtStart ("_.").trimCharactersAtEnd ("_.");
}

juce::String NamingTemplate::build (double bpm, const juce::String& key, int index) const
{
    juce::StringArray parts;

    if (prefix.trim().isNotEmpty())    parts.add (prefix.trim());
    if (category.trim().isNotEmpty())  parts.add (category.trim());
    if (includeBpm && bpm > 0.0)       parts.add (juce::String (juce::roundToInt (bpm)) + "BPM");
    if (includeKey && key.isNotEmpty()) parts.add (key);
    if (digits > 0)                    parts.add (juce::String (index).paddedLeft ('0', digits));

    auto name = sanitise (parts.joinIntoString ("_"));
    return name.isEmpty() ? juce::String ("Slice") : name;
}

//==============================================================================
WavBatchExporter::WavBatchExporter() = default;

WavBatchExporter::~WavBatchExporter()
{
    pool.removeAllJobs (true, 10000);
}

juce::File WavBatchExporter::uniqueFileFor (const juce::File& folder, const juce::String& baseName)
{
    const auto base = NamingTemplate::sanitise (baseName).isEmpty() ? juce::String ("Slice")
                                                                    : NamingTemplate::sanitise (baseName);
    auto f = folder.getChildFile (base + ".wav");

    for (int n = 2; f.exists(); ++n)
        f = folder.getChildFile (base + "_" + juce::String (n) + ".wav");

    return f;
}

bool WavBatchExporter::writeSliceToFile (const SampleSlice& slice, const juce::File& file, WavBitDepth depth,
                                         const juce::String& title, const juce::String& category,
                                         juce::String& errorMessage)
{
    if (auto r = file.getParentDirectory().createDirectory(); r.failed())
    {
        errorMessage = r.getErrorMessage();
        return false;
    }

    std::unique_ptr<juce::OutputStream> stream = std::make_unique<juce::FileOutputStream> (file);

    if (! static_cast<juce::FileOutputStream*> (stream.get())->openedOk())
    {
        errorMessage = "Could not open " + file.getFullPathName() + " for writing";
        return false;
    }

    // Metadata: RIFF INFO (title / genre / software), ACID (one-shot, root note, tempo)
    // and smpl (MIDI unity note) so samplers can pick up the detected key.
    std::unordered_map<juce::String, juce::String> meta;
    meta[juce::WavAudioFormat::riffInfoTitle]    = title;
    meta[juce::WavAudioFormat::riffInfoSoftware] = "JamSlicer";
    meta[juce::WavAudioFormat::riffInfoComment]  = "Captured " + slice.timestamp.toString (true, true)
                                                   + (slice.noteName.isNotEmpty() ? ", note " + slice.noteName : juce::String());

    if (category.isNotEmpty())
    {
        meta[juce::WavAudioFormat::riffInfoGenre]    = category;
        meta[juce::WavAudioFormat::riffInfoKeywords] = category;
    }

    meta[juce::WavAudioFormat::acidOneShot] = "1";

    if (slice.midiNote >= 0)
    {
        meta[juce::WavAudioFormat::acidRootSet]  = "1";
        meta[juce::WavAudioFormat::acidRootNote] = juce::String (slice.midiNote);
        meta["MidiUnityNote"]  = juce::String (slice.midiNote);
        meta["NumSampleLoops"] = "0";
    }

    if (slice.hostBpm > 0.0)
        meta[juce::WavAudioFormat::acidTempo] = juce::String (slice.hostBpm, 3);

    const auto options = juce::AudioFormatWriterOptions{}
                             .withSampleRate (slice.sampleRate)
                             .withNumChannels (slice.audio.getNumChannels())
                             .withBitsPerSample (depth == WavBitDepth::float32 ? 32 : 24)
                             .withSampleFormat (depth == WavBitDepth::float32
                                                    ? juce::AudioFormatWriterOptions::SampleFormat::floatingPoint
                                                    : juce::AudioFormatWriterOptions::SampleFormat::integral)
                             .withMetadataValues (meta);

    juce::WavAudioFormat wav;
    auto writer = wav.createWriterFor (stream, options);

    if (writer == nullptr)
    {
        errorMessage = "Could not create a WAV writer for " + file.getFileName();
        file.deleteFile();
        return false;
    }

    if (! writer->writeFromAudioSampleBuffer (slice.audio, 0, slice.audio.getNumSamples()))
    {
        errorMessage = "Write failed for " + file.getFileName();
        writer.reset();
        file.deleteFile();
        return false;
    }

    writer.reset();   // flushes + finalises the header
    return true;
}

bool WavBatchExporter::exportAsync (std::vector<ExportItem> items, juce::File folder, WavBitDepth depth,
                                    std::function<void (const ExportResult&)> onComplete)
{
    if (busy.exchange (true))
        return false;

    pool.addJob ([this, items = std::move (items), folder, depth, onComplete = std::move (onComplete)]
    {
        ExportResult result;
        result.folder = folder;

        if (auto r = folder.createDirectory(); r.failed())
        {
            result.errors.add (r.getErrorMessage());
        }
        else
        {
            for (const auto& item : items)
            {
                if (item.slice == nullptr)
                    continue;

                const auto file = uniqueFileFor (folder, item.fileName);
                juce::String error;

                if (writeSliceToFile (*item.slice, file, depth, file.getFileNameWithoutExtension(), item.category, error))
                    result.written.add (file);
                else
                    result.errors.add (error);
            }
        }

        busy.store (false);

        // The callback only captures what it needs; the caller guards its own lifetime (SafePointer).
        juce::MessageManager::callAsync ([onComplete, result] { if (onComplete) onComplete (result); });
    });

    return true;
}

} // namespace jamslicer
