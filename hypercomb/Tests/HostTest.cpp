// Offline smoke test: loads the built HyperComb.vst3 through JUCE's VST3 host,
// runs every factory preset with audio + a MIDI chord, checks for NaN / overs,
// measures CPU, and checks the comb tuning accuracy.
#include <juce_audio_processors/juce_audio_processors.h>
#include <iostream>

using namespace juce;

int main (int argc, char** argv)
{
    ScopedJuceInitialiser_GUI gui;
    if (argc < 2) { std::cerr << "usage: HostTest <path/to/HyperComb.vst3>\n"; return 2; }

    AudioPluginFormatManager fm;
    fm.addFormat (std::make_unique<VST3PluginFormat>());
    OwnedArray<PluginDescription> descs;
    VST3PluginFormat vst3;
    vst3.findAllTypesForFile (descs, argv[1]);
    if (descs.isEmpty()) { std::cerr << "no plugin found\n"; return 1; }

    const double sr = 48000.0; const int bs = 256;
    String err;
    auto plugin = fm.createPluginInstance (*descs[0], sr, bs, err);
    if (! plugin) { std::cerr << "load failed: " << err << "\n"; return 1; }

    std::cout << "Loaded: " << plugin->getName() << "  accepts MIDI: " << (plugin->acceptsMidi() ? "yes" : "no")
              << "  params: " << plugin->getParameters().size() << "  programs: " << plugin->getNumPrograms() << "\n";

    plugin->setPlayConfigDetails (2, 2, sr, bs);
    plugin->prepareToPlay (sr, bs);
    std::cout << "Latency: " << plugin->getLatencySamples() << " samples\n";

    int failures = 0;
    for (int prog = 0; prog < plugin->getNumPrograms(); ++prog)
    {
        plugin->setCurrentProgram (prog);
        AudioBuffer<float> buf (2, bs);
        const int blocks = (int) (sr * 6.0 / bs);
        float peak = 0.0f; double sumSq = 0.0; long count = 0; bool nan = false;
        double phase = 0.0;
        Random rng (1);
        const auto t0 = Time::getMillisecondCounterHiRes();

        for (int b = 0; b < blocks; ++b)
        {
            // Input: 55 Hz saw bass with gated noise bursts (wobble-ish), -6 dBFS
            for (int i = 0; i < bs; ++i)
            {
                phase += 55.0 / sr; phase -= std::floor (phase);
                const bool gate = ((b * bs + i) / 6000) % 2 == 0;
                const float s = (float) (2.0 * phase - 1.0) * 0.5f + (gate ? (rng.nextFloat() * 2.0f - 1.0f) * 0.1f : 0.0f);
                buf.setSample (0, i, s); buf.setSample (1, i, s);
            }
            MidiBuffer midi;
            if (b == blocks / 3)      { for (int n : { 48, 55, 58, 62 }) midi.addEvent (MidiMessage::noteOn (1, n, (uint8) 100), 0); }
            if (b == blocks / 3 + 80) { for (int n : { 48, 55, 58, 62 }) midi.addEvent (MidiMessage::noteOff (1, n), 0); }
            // Hammer some automation mid-run to test smoothing.
            if (b % 50 == 0)
                if (auto* p = plugin->getParameters()[ (b / 50) % plugin->getParameters().size() ])
                    p->setValue (rng.nextFloat());

            plugin->processBlock (buf, midi);
            for (int c = 0; c < 2; ++c)
                for (int i = 0; i < bs; ++i)
                {
                    const float v = buf.getSample (c, i);
                    if (! std::isfinite (v)) nan = true;
                    peak = jmax (peak, std::abs (v)); sumSq += (double) v * v; ++count;
                }
            plugin->setCurrentProgram (prog); // restore preset after the random automation
        }

        const double ms = Time::getMillisecondCounterHiRes() - t0;
        const double rtPct = ms / 6000.0 * 100.0;
        const double rmsDb = Decibels::gainToDecibels (std::sqrt (sumSq / (double) count));
        const bool ok = ! nan && peak <= 1.0f && rmsDb > -80.0;
        failures += ok ? 0 : 1;
        std::cout << (ok ? "PASS " : "FAIL ") << plugin->getProgramName (prog).paddedRight (' ', 18)
                  << " peak " << String (peak, 3) << "  rms " << String (rmsDb, 1) << " dB"
                  << "  nan " << (nan ? "YES" : "no") << "  CPU " << String (rtPct, 1) << "% of realtime\n";
    }

    // ---- Tuning accuracy: single voice, impulse in, find the strongest spectral peak.
    auto setParam = [&] (const String& name, float realValue)
    {
        for (auto* p : plugin->getParameters())
            if (auto* hp = dynamic_cast<HostedAudioProcessorParameter*> (p))
                if (hp->getName (64) == name)
                {
                    // Binary search the normalised value whose text matches the real value.
                    float lo = 0.0f, hi = 1.0f;
                    for (int k = 0; k < 40; ++k)
                    {
                        const float mid = 0.5f * (lo + hi);
                        (hp->getText (mid, 32).getFloatValue() * (hp->getText (mid, 32).containsIgnoreCase ("khz") ? 1000.0f : 1.0f) < realValue ? lo : hi) = mid;
                    }
                    hp->setValue (0.5f * (lo + hi));
                }
    };

    for (float targetHz : { 55.0f, 220.0f, 880.0f })
        for (int neg = 0; neg < 2; ++neg)
        {
            plugin->setCurrentProgram (0);
            setParam ("Disperser Stages", 0); setParam ("Comb Voices", 1); setParam ("Comb Unison Detune", 0);
            setParam ("Comb Stereo Width", 0); setParam ("Hyper Crunch", 0); setParam ("Env Amount", 0);
            setParam ("Loop High-Cut", 20000); setParam ("Loop Low-Cut", 10); setParam ("Loop Drive", 0);
            setParam ("Feedback", 97); setParam ("Comb Base Freq", targetHz); setParam ("Feedback Negative", (float) neg);
            setParam ("Sub Bypass", 0); setParam ("Output Gain", -12);

            const int N = 1 << 16;
            AudioBuffer<float> all (1, N);
            AudioBuffer<float> buf (2, bs);
            for (int b = 0; b < N / bs + 40; ++b)
            {
                buf.clear();
                if (b == 40) { buf.setSample (0, 0, 0.5f); buf.setSample (1, 0, 0.5f); }
                MidiBuffer m; plugin->processBlock (buf, m);
                if (b >= 40 && (b - 40) * bs < N) all.copyFrom (0, (b - 40) * bs, buf, 0, 0, bs);
            }
            std::vector<double> mag (N / 2);
            // Plain DFT around the expected region is enough (fast: limited band).
            double bestF = 0, best = 0;
            for (double f = targetHz * 0.8; f < targetHz * 1.25; f += 0.05)
            {
                double re = 0, im = 0;
                for (int i = 0; i < N; i += 1) { const double ph = 2.0 * MathConstants<double>::pi * f * i / sr; re += all.getSample (0, i) * std::cos (ph); im -= all.getSample (0, i) * std::sin (ph); }
                const double a = re * re + im * im;
                if (a > best) { best = a; bestF = f; }
            }
            const double cents = 1200.0 * std::log2 (bestF / targetHz);
            const bool ok = std::abs (cents) < 15.0;
            failures += ok ? 0 : 1;
            std::cout << (ok ? "PASS " : "FAIL ") << "tuning " << targetHz << " Hz " << (neg ? "(- polarity)" : "(+ polarity)")
                      << " -> peak " << String (bestF, 2) << " Hz (" << String (cents, 1) << " cents)\n";
        }

    plugin->releaseResources();
    plugin.reset();
    std::cout << (failures == 0 ? "ALL PRESETS PASSED\n" : "FAILURES: " + std::to_string (failures) + "\n");
    return failures == 0 ? 0 : 1;
}
