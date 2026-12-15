#pragma once

#include <juce_core/juce_core.h>
#include <array>

/** Lock-free single-producer / single-consumer stereo sample FIFO (audio -> UI). */
class SpectrumFifo
{
public:
    static constexpr int capacity = 8192;

    void push (const float* left, const float* right, int n) noexcept
    {
        const auto scope = fifo.write (n);
        copyIn (scope.startIndex1, scope.blockSize1, left, right, 0);
        copyIn (scope.startIndex2, scope.blockSize2, left, right, scope.blockSize1);
    }

    /** Pops up to n frames; returns the number read. */
    int pop (float* left, float* right, int n) noexcept
    {
        const auto scope = fifo.read (juce::jmin (n, fifo.getNumReady()));
        for (int i = 0; i < scope.blockSize1; ++i) { left[i] = bufL[(size_t) (scope.startIndex1 + i)]; right[i] = bufR[(size_t) (scope.startIndex1 + i)]; }
        for (int i = 0; i < scope.blockSize2; ++i) { left[scope.blockSize1 + i] = bufL[(size_t) (scope.startIndex2 + i)]; right[scope.blockSize1 + i] = bufR[(size_t) (scope.startIndex2 + i)]; }
        return scope.blockSize1 + scope.blockSize2;
    }

private:
    void copyIn (int start, int size, const float* l, const float* r, int offset) noexcept
    {
        for (int i = 0; i < size; ++i)
        {
            bufL[(size_t) (start + i)] = l[offset + i];
            bufR[(size_t) (start + i)] = r[offset + i];
        }
    }

    juce::AbstractFifo fifo { capacity };
    std::array<float, capacity> bufL {}, bufR {};
};
