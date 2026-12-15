// Headless checks for the slicing engine and WAV export.
// Feeds synthetic dubstep-style bass hits through TransientSliceEngine exactly like processBlock does.

#include "DSP/TransientSliceEngine.h"
#include "Export/WavBatchExporter.h"

#include <juce_events/juce_events.h>

#include <cmath>
#include <cstdio>
#include <cstring>

using namespace jamslicer;

namespace
{
    int failures = 0;

    void check (bool ok, const juce::String& what)
    {
        std::printf ("[%s] %s\n", ok ? "PASS" : "FAIL", what.toRawUTF8());
        if (! ok) ++failures;
    }

    // Rich, decaying bass hit: saw-ish fundamental + sub, sharp attack.
    void addHit (std::vector<float>& out, double sr, int startSample, double hz, double lengthSec)
    {
        const auto n = (int) (lengthSec * sr);
        for (int i = 0; i < n && startSample + i < (int) out.size(); ++i)
        {
            const auto t = i / sr;
            const auto env = std::exp (-t * 4.0) * std::min (1.0, t / 0.002);
            double s = 0.0;
            for (int h = 1; h <= 6; ++h)
                s += std::sin (juce::MathConstants<double>::twoPi * hz * h * t) / h;
            out[(size_t) (startSample + i)] += (float) (0.5 * env * s);
        }
    }
}

int main()
{
    juce::ScopedJuceInitialiser_GUI juceInit;   // message manager for the exporter callback

    const double sr = 48000.0;
    const int block = 512;

    std::vector<float> signal ((size_t) (sr * 6.0), 0.0f);
    addHit (signal, sr, (int) (0.50 * sr), 55.0,  0.9);    // A1
    addHit (signal, sr, (int) (2.00 * sr), 46.25, 0.9);    // F#1
    addHit (signal, sr, (int) (3.50 * sr), 110.0, 0.7);    // A2
    // 5 ms click - must be rejected by Min Length
    for (int i = 0; i < (int) (0.005 * sr); ++i)
        signal[(size_t) ((int) (5.0 * sr) + i)] = 0.8f * ((i % 2) ? 1.0f : -1.0f);

    TransientSliceEngine engine;
    engine.prepare (sr, block, 2);

    EngineParameters p;
    p.armed = true;
    p.thresholdDb = -24.0f;
    p.floorDb = -50.0f;
    p.holdMs = 150.0f;
    p.preRollMs = 10.0f;
    p.minLengthMs = 80.0f;

    juce::AudioBuffer<float> buffer (2, block);
    std::vector<SampleSlicePtr> slices;

    for (size_t pos = 0; pos < signal.size(); pos += block)
    {
        const auto n = (int) std::min<size_t> (block, signal.size() - pos);
        for (int ch = 0; ch < 2; ++ch)
            buffer.copyFrom (ch, 0, signal.data() + pos, n);

        juce::AudioBuffer<float> copy (buffer);
        engine.process (buffer, n, p, 140.0);

        bool unchanged = true;
        for (int ch = 0; ch < 2; ++ch)
            for (int i = 0; i < n; ++i)
                unchanged = unchanged && std::memcmp (buffer.getReadPointer (ch) + i, copy.getReadPointer (ch) + i, sizeof (float)) == 0;
        if (! unchanged) { check (false, "engine must not modify the audio"); break; }

        engine.drainEvents (true, [&] (SampleSlicePtr s) { slices.push_back (s); });
    }

    check (slices.size() == 3, "3 hits captured, click ignored (got " + juce::String ((int) slices.size()) + ")");

    const char* expected[] = { "A1", "F#1", "A2" };
    for (size_t i = 0; i < std::min<size_t> (3, slices.size()); ++i)
    {
        auto& s = *slices[i];
        check (s.noteName == expected[i], "slice " + juce::String ((int) i + 1) + " note " + s.noteName
                                              + " (" + juce::String (s.pitchHz, 2) + " Hz), expected " + expected[i]);
        check (s.durationMs > 500.0 && s.durationMs < 1500.0, "slice length plausible: " + juce::String (s.durationMs, 1) + " ms");
        check (std::abs (s.audio.getSample (0, 0)) < 1.0e-3f && std::abs (s.audio.getSample (0, s.audio.getNumSamples() - 1)) < 1.0e-3f,
               "slice starts/ends at ~zero (fade + zero-cross)");
        check (std::abs (s.hostBpm - 140.0) < 1.0e-9, "BPM captured with slice");
    }

    if (! slices.empty())
    {
        // Pre-roll: the attack must be fully inside the slice (first ~10 ms is quiet pre-roll).
        const auto& a = slices[0]->audio;
        const auto preRollPeak = a.getMagnitude (0, 0, (int) (0.008 * sr));
        check (preRollPeak < 0.05f, "pre-roll region precedes the transient (peak " + juce::String (preRollPeak, 4) + ")");
    }

    // Naming template
    NamingTemplate t;
    t.prefix = "Bass"; t.category = "Growl"; t.includeBpm = true; t.includeKey = true; t.digits = 3;
    check (t.build (140.0, "F#", 1) == "Bass_Growl_140BPM_F#_001", "template: " + t.build (140.0, "F#", 1));

    // Export round-trip (24-bit + 32-bit float)
    auto dir = juce::File::getSpecialLocation (juce::File::tempDirectory).getChildFile ("JamSlicerTest");
    dir.deleteRecursively();

    for (auto depth : { WavBitDepth::int24, WavBitDepth::float32 })
    {
        if (slices.empty()) break;
        const auto f = WavBatchExporter::uniqueFileFor (dir, "Bass_Growl_140BPM_A_001");
        juce::String err;
        const auto ok = WavBatchExporter::writeSliceToFile (*slices[0], f, depth, f.getFileNameWithoutExtension(), "Growl", err);
        check (ok, "write " + f.getFileName() + (err.isNotEmpty() ? " (" + err + ")" : juce::String()));

        juce::WavAudioFormat wav;
        if (auto reader = std::unique_ptr<juce::AudioFormatReader> (wav.createReaderFor (f.createInputStream().release(), true)))
        {
            check (reader->lengthInSamples == slices[0]->audio.getNumSamples(), "length round-trips");
            check ((int) reader->bitsPerSample == (depth == WavBitDepth::float32 ? 32 : 24)
                       && reader->usesFloatingPointData == (depth == WavBitDepth::float32),
                   "bit depth " + juce::String (reader->bitsPerSample) + (reader->usesFloatingPointData ? " float" : " int"));
            check (reader->metadataValues[juce::WavAudioFormat::acidRootNote] == "33", "ACID root note = 33 (A1): "
                       + reader->metadataValues[juce::WavAudioFormat::acidRootNote]);
        }
        else
        {
            check (false, "could not read back " + f.getFileName());
        }
    }

    check (WavBatchExporter::uniqueFileFor (dir, "Bass_Growl_140BPM_A_001").getFileName() == "Bass_Growl_140BPM_A_001_3.wav",
           "no overwrite: unique name " + WavBatchExporter::uniqueFileFor (dir, "Bass_Growl_140BPM_A_001").getFileName());

    dir.deleteRecursively();

    std::printf ("\n%s (%d failures)\n", failures == 0 ? "ALL TESTS PASSED" : "TESTS FAILED", failures);
    return failures == 0 ? 0 : 1;
}
