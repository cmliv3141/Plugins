# HyperComb

**Multi-voice spectral comb, all-pass disperser and resonator** for dubstep, color bass and tearout sound design.
VST3 / AU / Standalone audio effect with MIDI input, built with JUCE 8 and CMake (C++20).

![HyperComb UI](docs/screenshot.png)

## What it does

```
in ─┬──────────────────────────────────────────── dry (latency-matched) ─────────────┐
    └─ Sub crossover (LR4) ─ low ─ mono ──────────────────────────────┐               │
                 └─ high ─ Phase Disperser ─ 2x OS ─ Ultra-Comb ×8 ───┤               │
                                              (Feedback Loop Shaper)  │               │
                                       ─ 1x ─ Hyper Crunch (OTT) ──── + ── Dry/Wet ── Output ── Safety limiter ── out
```

| Section | Controls |
|---|---|
| **Phase Disperser** | 0–64 all-pass stages, centre 20 Hz–10 kHz, Pinch (spread ↔ high-Q stack), mode 2nd-order / 1st-order / hybrid. Group-delay curve shown live. |
| **Ultra-Comb** | 8 fractional delay lines per channel (3rd-order Hermite). Tuning: Free/Hz (20–2000 Hz + unison detune), Chord (Octaves, Fifths, Minor 7th, Major 9th, Suspended), MIDI Notes. Voices 1–8, stereo width (L/R detune), glide, MIDI latch. |
| **Feedback Loop** | Feedback 0–100 % with +/– polarity (– = hollow odd harmonics, pitch kept), in-loop low-cut + high-cut, in-loop frequency shifter (±500 Hz), in-loop tanh / algebraic soft clipper with drive. The loop is tuning-compensated (within ~2 cents). |
| **Modulation** | Envelope follower (amount, attack, release, target) and multi-shape LFO (sine, triangle, saw up/down, square, S&H; free Hz or tempo-synced) → Comb pitch, Disperser freq, or both. |
| **Sub-Bypass / Dry-Wet** | Sub-safe mono bypass below the crossover (30–300 Hz), Hyper Crunch OTT-style 3-band up/down compressor with tilt, comb amount, dry/wet, output gain, then a hard -0.3 dBFS safety limiter. |
| **XY Macro** | X = comb pitch (±24 st) + unison spread. Y = feedback + disperser pinch. Both axes are automatable parameters. Double-click to re-centre. |

Factory presets: **Metallic Tearout, Color Bass Chord, Laser Squelch, Neuro Formant, Sub-Safe Flanger**.

Real-time safety: nothing is allocated in `processBlock`; every delay line, the oversampler and all filter state are created in `prepareToPlay`. Delay times and cut-offs are smoothed with `juce::SmoothedValue`.

## Building

Requirements: CMake 3.22+, a C++20 compiler, Git. JUCE 8 is downloaded automatically
(or drop a JUCE checkout into `hypercomb/JUCE/` to use that instead).

### Windows (Visual Studio 2022 or later)

```powershell
cd hypercomb
cmake -B build -A x64
cmake --build build --config Release --target HyperComb_VST3 HyperComb_Standalone
```

Output: `build\HyperComb_artefacts\Release\VST3\HyperComb.vst3`

### macOS (VST3 + AU, universal binary)

```bash
cd hypercomb
cmake -B build -G Xcode -DCMAKE_OSX_ARCHITECTURES="arm64;x86_64"
cmake --build build --config Release
```

### Linux

```bash
sudo apt install libasound2-dev libfreetype-dev libfontconfig1-dev libx11-dev libxcomposite-dev \
  libxcursor-dev libxext-dev libxinerama-dev libxrandr-dev libxrender-dev libglu1-mesa-dev ninja-build
cd hypercomb
cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build
```

Add `-DHYPERCOMB_COPY_AFTER_BUILD=ON` to copy the plug-in into the system plug-in folder after each build
(on Windows that needs an administrator terminal).

### Pre-built downloads (no compiler needed)

Every push runs the **HyperComb build** GitHub Action for Windows, macOS and Linux. Open the repo's
**Actions** tab → latest *HyperComb build* run → **Artifacts**, and download `HyperComb-Windows-VST3`.

### Smoke test

```bash
cmake -B build -DHYPERCOMB_BUILD_TESTS=ON
cmake --build build --target HostTest
./build/HostTest_artefacts/Release/HostTest build/HyperComb_artefacts/Release/VST3/HyperComb.vst3
```

Loads the built VST3 through JUCE's VST3 host, runs all five presets with audio, a MIDI chord and random
automation (checks for NaN and clipping, reports CPU), then checks the comb tuning at 55 / 220 / 880 Hz for both polarities.

## Installing in Ableton Live (Windows)

1. Copy the whole `HyperComb.vst3` folder to `C:\Program Files\Common Files\VST3\`.
2. In Live: **Options → Preferences → Plug-Ins**, turn **Use VST3 Plug-In System Folders** on, then click **Rescan**.
3. HyperComb appears in the browser under **Plug-Ins → VST3 → HyperComb Audio**.

macOS: copy `HyperComb.vst3` to `~/Library/Audio/Plug-Ins/VST3/` (and `HyperComb.component` to `~/Library/Audio/Plug-Ins/Components/` for AU), then rescan.

## Playing MIDI chords into HyperComb in Ableton Live

HyperComb is an **audio effect with a MIDI input**, so it sits on your bass track and a separate MIDI track plays it:

1. Drop **HyperComb** on the audio (or instrument) track carrying your bass.
2. Set the comb **TUNING** to **Chord** (lowest held note becomes the chord root) or **MIDI Notes** (each held note tunes a comb voice; voices beyond the held notes stack octaves).
3. Create a new **MIDI track**. In its **I/O** section (View → In/Out if hidden):
   - **MIDI From**: your keyboard (or leave it empty and draw clips).
   - **MIDI To**: the bass track. In the second dropdown pick **HyperComb**.
   - Set **Monitor** to **In** if you play live.
4. Play or sequence chords on the MIDI track. The header shows *MIDI: N notes tuning the comb*.
5. **MIDI LATCH** (on by default) keeps the last chord after you release the keys; turn it off to go back to the BASE knob when no keys are held.
6. Turn up **GLIDE** for portamento between chords.

Tips: automate the XY pad (`XY Pitch/Spread`, `XY Feedback/Pinch`) for performance sweeps; keep **SUB SAFE** on so the
sub stays mono and untouched while the comb shreds everything above the crossover.

## Source layout

```
CMakeLists.txt
Source/
  Parameters.h/.cpp        parameter IDs, ranges and choice lists
  Presets.h                5 factory presets
  PluginProcessor.h/.cpp   signal flow, MIDI tuning, chunked modulation, latency compensation
  PluginEditor.h/.cpp      900x550 UI
  DSP/PhaseDisperser.h     Module A: all-pass cascade with click-free stage crossfades
  DSP/UltraCombBank.h      Module B: 8-voice Hermite comb bank
  DSP/FeedbackLoopShaper.h in-loop damping, Hilbert frequency shifter, soft clippers
  DSP/ModEngine.h          Module C: envelope follower + multi-shape LFO
  DSP/HyperCrunch.h        OTT-style 3-band compressor + safety limiter
  DSP/SpectrumFifo.h       lock-free audio→UI FIFO
  UI/                      look-and-feel, spectrum + phase scope, XY pad, group-delay curve
Tests/HostTest.cpp         offline VST3 smoke test
```
