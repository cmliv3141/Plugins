#pragma once

#include <juce_audio_processors/juce_audio_processors.h>

// Central list of parameter IDs, ranges and choice lists.
namespace ParamIDs
{
    // Disperser
    inline constexpr const char* dispStages = "disp_stages";
    inline constexpr const char* dispFreq   = "disp_freq";
    inline constexpr const char* dispPinch  = "disp_pinch";
    inline constexpr const char* dispMode   = "disp_mode";

    // Ultra-Comb
    inline constexpr const char* combMode   = "comb_mode";
    inline constexpr const char* combChord  = "comb_chord";
    inline constexpr const char* combFreq   = "comb_freq";
    inline constexpr const char* combDetune = "comb_detune";
    inline constexpr const char* combVoices = "comb_voices";
    inline constexpr const char* combWidth  = "comb_width";
    inline constexpr const char* combGlide  = "comb_glide";
    inline constexpr const char* midiLatch  = "midi_latch";

    // Feedback loop
    inline constexpr const char* fbAmount   = "fb_amount";
    inline constexpr const char* fbPolarity = "fb_polarity";
    inline constexpr const char* fbHiCut    = "fb_hicut";
    inline constexpr const char* fbLoCut    = "fb_locut";
    inline constexpr const char* fbDrive    = "fb_drive";
    inline constexpr const char* fbShift    = "fb_shift";
    inline constexpr const char* fbSatType  = "fb_sattype";

    // Modulation
    inline constexpr const char* envAmount  = "env_amount";
    inline constexpr const char* envAttack  = "env_attack";
    inline constexpr const char* envRelease = "env_release";
    inline constexpr const char* envTarget  = "env_target";
    inline constexpr const char* lfoRate    = "lfo_rate";
    inline constexpr const char* lfoSync    = "lfo_sync";
    inline constexpr const char* lfoDiv     = "lfo_div";
    inline constexpr const char* lfoShape   = "lfo_shape";
    inline constexpr const char* lfoDepth   = "lfo_depth";
    inline constexpr const char* lfoTarget  = "lfo_target";

    // XY macro pad
    inline constexpr const char* xyX        = "xy_x";
    inline constexpr const char* xyY        = "xy_y";

    // Output / Sub-bypass / Dry-Wet
    inline constexpr const char* crunch     = "crunch";
    inline constexpr const char* crunchTilt = "crunch_tilt";
    inline constexpr const char* combAmount = "comb_amount";
    inline constexpr const char* subBypass  = "sub_bypass";
    inline constexpr const char* subXover   = "sub_xover";
    inline constexpr const char* mix        = "mix";
    inline constexpr const char* outGain    = "out_gain";
}

namespace ParamChoices
{
    inline const juce::StringArray dispMode  { "2nd-Order", "1st-Order", "Hybrid" };
    inline const juce::StringArray combMode  { "Free / Hz", "Chord", "MIDI Notes" };
    inline const juce::StringArray combChord { "Octaves", "Fifths", "Minor 7th", "Major 9th", "Suspended" };
    inline const juce::StringArray satType   { "Tanh", "Algebraic" };
    inline const juce::StringArray modTarget { "Comb Pitch", "Disperser Freq", "Both" };
    inline const juce::StringArray lfoShape  { "Sine", "Triangle", "Saw Up", "Saw Down", "Square", "Sample & Hold" };
    inline const juce::StringArray lfoDiv    { "4 Bars", "2 Bars", "1 Bar", "1/2", "1/4", "1/4 T", "1/8", "1/8 D", "1/8 T", "1/16", "1/16 T", "1/32" };

    // Length of each division in quarter-note beats, parallel to lfoDiv.
    inline constexpr double lfoDivBeats[] { 16.0, 8.0, 4.0, 2.0, 1.0, 2.0 / 3.0, 0.5, 0.75, 1.0 / 3.0, 0.25, 1.0 / 6.0, 0.125 };
}

juce::AudioProcessorValueTreeState::ParameterLayout createParameterLayout();
