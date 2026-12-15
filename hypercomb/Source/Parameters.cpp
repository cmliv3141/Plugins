#include "Parameters.h"

using namespace juce;

namespace
{
    NormalisableRange<float> logRange (float lo, float hi)
    {
        NormalisableRange<float> r (lo, hi);
        r.setSkewForCentre (std::sqrt (lo * hi)); // geometric centre = logarithmic feel
        return r;
    }

    AudioParameterFloatAttributes hz()
    {
        return AudioParameterFloatAttributes().withLabel ("Hz")
            .withStringFromValueFunction ([] (float v, int) { return v >= 1000.0f ? String (v / 1000.0f, 2) + " kHz" : String (v, v < 100.0f ? 1 : 0) + " Hz"; });
    }

    AudioParameterFloatAttributes pct()
    {
        return AudioParameterFloatAttributes().withLabel ("%")
            .withStringFromValueFunction ([] (float v, int) { return String (v, 0) + " %"; });
    }

    AudioParameterFloatAttributes withUnit (const char* unit, int decimals)
    {
        return AudioParameterFloatAttributes().withLabel (unit)
            .withStringFromValueFunction ([unit, decimals] (float v, int) { return String (v, decimals) + " " + unit; });
    }

    AudioParameterFloatAttributes ms()
    {
        return AudioParameterFloatAttributes().withLabel ("ms")
            .withStringFromValueFunction ([] (float v, int) { return String (v, v < 10.0f ? 1 : 0) + " ms"; });
    }

    template <typename P, typename... Args>
    void add (AudioProcessorValueTreeState::ParameterLayout& l, const char* id, Args&&... args)
    {
        l.add (std::make_unique<P> (ParameterID { id, 1 }, std::forward<Args> (args)...));
    }
}

AudioProcessorValueTreeState::ParameterLayout createParameterLayout()
{
    using F = AudioParameterFloat;
    using C = AudioParameterChoice;
    using B = AudioParameterBool;
    using I = AudioParameterInt;
    namespace id = ParamIDs;
    namespace ch = ParamChoices;

    AudioProcessorValueTreeState::ParameterLayout l;

    // ---- Disperser
    add<I> (l, id::dispStages, "Disperser Stages", 0, 64, 16);
    add<F> (l, id::dispFreq,   "Disperser Freq", logRange (20.0f, 10000.0f), 600.0f, hz());
    add<F> (l, id::dispPinch,  "Disperser Pinch", NormalisableRange<float> (0.0f, 100.0f), 60.0f, pct());
    add<C> (l, id::dispMode,   "Disperser Mode", ch::dispMode, 0);

    // ---- Ultra-Comb
    add<C> (l, id::combMode,   "Comb Tuning Mode", ch::combMode, 0);
    add<C> (l, id::combChord,  "Comb Chord", ch::combChord, 0);
    add<F> (l, id::combFreq,   "Comb Base Freq", logRange (20.0f, 2000.0f), 110.0f, hz());
    add<F> (l, id::combDetune, "Comb Unison Detune", NormalisableRange<float> (0.0f, 100.0f), 12.0f, withUnit ("ct", 1));
    add<I> (l, id::combVoices, "Comb Voices", 1, 8, 4);
    add<F> (l, id::combWidth,  "Comb Stereo Width", NormalisableRange<float> (0.0f, 100.0f), 40.0f, pct());
    add<F> (l, id::combGlide,  "Comb Glide", NormalisableRange<float> (1.0f, 2000.0f, 0.0f, 0.35f), 40.0f, ms());
    add<B> (l, id::midiLatch,  "MIDI Latch", true);

    // ---- Feedback loop
    add<F> (l, id::fbAmount,   "Feedback", NormalisableRange<float> (0.0f, 100.0f), 85.0f, pct());
    add<B> (l, id::fbPolarity, "Feedback Negative", false);
    add<F> (l, id::fbHiCut,    "Loop High-Cut", logRange (200.0f, 20000.0f), 9000.0f, hz());
    add<F> (l, id::fbLoCut,    "Loop Low-Cut", logRange (10.0f, 2000.0f), 40.0f, hz());
    add<F> (l, id::fbDrive,    "Loop Drive", NormalisableRange<float> (0.0f, 24.0f), 6.0f, withUnit ("dB", 1));
    add<F> (l, id::fbShift,    "Loop Freq Shift", NormalisableRange<float> (-500.0f, 500.0f, 0.0f, 0.5f, true), 0.0f, withUnit ("Hz", 1));
    add<C> (l, id::fbSatType,  "Loop Saturation", ch::satType, 0);

    // ---- Modulation
    add<F> (l, id::envAmount,  "Env Amount", NormalisableRange<float> (-100.0f, 100.0f), 0.0f, pct());
    add<F> (l, id::envAttack,  "Env Attack", NormalisableRange<float> (0.1f, 200.0f, 0.0f, 0.4f), 5.0f, ms());
    add<F> (l, id::envRelease, "Env Release", NormalisableRange<float> (5.0f, 2000.0f, 0.0f, 0.4f), 150.0f, ms());
    add<C> (l, id::envTarget,  "Env Target", ch::modTarget, 0);
    add<F> (l, id::lfoRate,    "LFO Rate", NormalisableRange<float> (0.01f, 20.0f, 0.0f, 0.3f), 1.0f, withUnit ("Hz", 2));
    add<B> (l, id::lfoSync,    "LFO Tempo Sync", true);
    add<C> (l, id::lfoDiv,     "LFO Division", ch::lfoDiv, 4);
    add<C> (l, id::lfoShape,   "LFO Shape", ch::lfoShape, 0);
    add<F> (l, id::lfoDepth,   "LFO Depth", NormalisableRange<float> (0.0f, 100.0f), 0.0f, pct());
    add<C> (l, id::lfoTarget,  "LFO Target", ch::modTarget, 1);

    // ---- XY pad macros (0.5 = neutral)
    add<F> (l, id::xyX,        "XY Pitch/Spread", NormalisableRange<float> (0.0f, 1.0f), 0.5f, withUnit ("", 2));
    add<F> (l, id::xyY,        "XY Feedback/Pinch", NormalisableRange<float> (0.0f, 1.0f), 0.5f, withUnit ("", 2));

    // ---- Output
    add<F> (l, id::crunch,     "Hyper Crunch", NormalisableRange<float> (0.0f, 100.0f), 0.0f, pct());
    add<F> (l, id::crunchTilt, "Crunch Tilt (Down/Up)", NormalisableRange<float> (-100.0f, 100.0f), 0.0f, pct());
    add<F> (l, id::combAmount, "Comb Amount", NormalisableRange<float> (0.0f, 100.0f), 100.0f, pct());
    add<B> (l, id::subBypass,  "Sub Bypass", true);
    add<F> (l, id::subXover,   "Sub Crossover", logRange (30.0f, 300.0f), 120.0f, hz());
    add<F> (l, id::mix,        "Dry/Wet", NormalisableRange<float> (0.0f, 100.0f), 100.0f, pct());
    add<F> (l, id::outGain,    "Output Gain", NormalisableRange<float> (-24.0f, 12.0f), 0.0f, withUnit ("dB", 1));

    return l;
}
