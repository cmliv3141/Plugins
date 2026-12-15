#pragma once

#include "Parameters.h"
#include <array>
#include <initializer_list>
#include <utility>

/** The 5 hard-coded factory presets. Values are in real parameter units
    (choices / ints by index, bools as 0 / 1). Parameters not listed fall
    back to their defaults. */
struct FactoryPreset
{
    const char* name;
    std::initializer_list<std::pair<const char*, float>> values;
};

namespace Presets
{
    using namespace ParamIDs;

    inline const std::array<FactoryPreset, 5>& getFactoryPresets()
    {
        static const std::array<FactoryPreset, 5> presets {{
            { "Metallic Tearout", {
                { dispStages, 8 }, { dispFreq, 1200 }, { dispPinch, 40 }, { dispMode, 0 },
                { combMode, 0 }, { combFreq, 220 }, { combDetune, 18 }, { combVoices, 6 }, { combWidth, 55 }, { combGlide, 20 },
                { fbAmount, 92 }, { fbPolarity, 0 }, { fbHiCut, 12000 }, { fbLoCut, 120 }, { fbDrive, 12 }, { fbShift, 0 }, { fbSatType, 0 },
                { envAmount, 35 }, { envAttack, 2 }, { envRelease, 120 }, { envTarget, 0 },
                { lfoDepth, 0 },
                { crunch, 55 }, { crunchTilt, 0 }, { combAmount, 100 }, { subBypass, 1 }, { subXover, 120 }, { mix, 100 }, { outGain, -3 } } },

            { "Color Bass Chord", {
                { dispStages, 4 }, { dispFreq, 800 }, { dispPinch, 30 }, { dispMode, 2 },
                { combMode, 1 }, { combChord, 3 }, { combFreq, 130.8f }, { combDetune, 8 }, { combVoices, 8 }, { combWidth, 70 }, { combGlide, 60 },
                { fbAmount, 88 }, { fbPolarity, 0 }, { fbHiCut, 7000 }, { fbLoCut, 60 }, { fbDrive, 4 }, { fbShift, 0 }, { fbSatType, 0 },
                { envAmount, 0 },
                { lfoSync, 1 }, { lfoDiv, 2 }, { lfoShape, 0 }, { lfoDepth, 30 }, { lfoTarget, 1 },
                { crunch, 30 }, { crunchTilt, 0 }, { combAmount, 100 }, { subBypass, 1 }, { subXover, 120 }, { mix, 80 }, { outGain, -2 } } },

            { "Laser Squelch", {
                { dispStages, 48 }, { dispFreq, 2500 }, { dispPinch, 90 }, { dispMode, 0 },
                { combMode, 0 }, { combFreq, 440 }, { combDetune, 5 }, { combVoices, 2 }, { combWidth, 30 }, { combGlide, 10 },
                { fbAmount, 70 }, { fbPolarity, 1 }, { fbHiCut, 6000 }, { fbLoCut, 200 }, { fbDrive, 8 }, { fbShift, 35 }, { fbSatType, 0 },
                { envAmount, 80 }, { envAttack, 1 }, { envRelease, 80 }, { envTarget, 1 },
                { lfoSync, 1 }, { lfoDiv, 6 }, { lfoShape, 3 }, { lfoDepth, 40 }, { lfoTarget, 1 },
                { crunch, 40 }, { crunchTilt, -20 }, { combAmount, 100 }, { subBypass, 1 }, { subXover, 120 }, { mix, 100 }, { outGain, -3 } } },

            { "Neuro Formant", {
                { dispStages, 16 }, { dispFreq, 450 }, { dispPinch, 60 }, { dispMode, 0 },
                { combMode, 1 }, { combChord, 1 }, { combFreq, 98 }, { combDetune, 25 }, { combVoices, 4 }, { combWidth, 40 }, { combGlide, 120 },
                { fbAmount, 95 }, { fbPolarity, 1 }, { fbHiCut, 3500 }, { fbLoCut, 90 }, { fbDrive, 15 }, { fbShift, -12 }, { fbSatType, 1 },
                { envAmount, 0 },
                { lfoSync, 1 }, { lfoDiv, 5 }, { lfoShape, 1 }, { lfoDepth, 45 }, { lfoTarget, 2 },
                { crunch, 70 }, { crunchTilt, 20 }, { combAmount, 100 }, { subBypass, 1 }, { subXover, 110 }, { mix, 100 }, { outGain, -4 } } },

            { "Sub-Safe Flanger", {
                { dispStages, 0 }, { dispFreq, 600 }, { dispPinch, 50 },
                { combMode, 0 }, { combFreq, 300 }, { combDetune, 30 }, { combVoices, 3 }, { combWidth, 80 }, { combGlide, 300 },
                { fbAmount, 65 }, { fbPolarity, 0 }, { fbHiCut, 14000 }, { fbLoCut, 150 }, { fbDrive, 2 }, { fbShift, 0 }, { fbSatType, 0 },
                { envAmount, 0 },
                { lfoSync, 1 }, { lfoDiv, 1 }, { lfoShape, 0 }, { lfoDepth, 60 }, { lfoTarget, 0 },
                { crunch, 0 }, { crunchTilt, 0 }, { combAmount, 50 }, { subBypass, 1 }, { subXover, 150 }, { mix, 60 }, { outGain, 0 } } },
        }};
        return presets;
    }
}
