# JamSlicer

Real-time transient sample extractor (VST3 / AU / Standalone, JUCE 8 + CMake, C++20).

Put it on an Ableton Live audio or resampling track, arm it, and jam. Every bass hit that rises above
the threshold is captured (with pre-roll so the attack is never clipped), closed when it falls below
the silence floor for the hold time, cleaned up with zero-crossing snapping and short cosine fades,
pitch-detected, and listed in the plug-in. Audition, rename in bulk, drag straight into a Drum Rack /
Simpler / Arrangement, or export to a folder as 24-bit or 32-bit float WAV.

The plug-in is an `Fx`: incoming audio passes through `processBlock` untouched. The only thing ever
added to the output is the audition voice while you preview a slice.

![JamSlicer UI](docs/screenshot-linux.png)

## Build

Requirements: CMake 3.22+, a C++20 compiler (Xcode 14+, Visual Studio 2022, GCC 11+/Clang 14+), git.
JUCE 8.0.15 is fetched automatically. To use a local JUCE checkout instead add `-DJUCE_PATH=/path/to/JUCE`.

### macOS: build and install into `~/Library/Audio/Plug-Ins/VST3` (and AU into `Components`)

```bash
cmake -S . -B build -G Xcode -DJAMSLICER_COPY_AFTER_BUILD=ON
cmake --build build --config Release
```

Or, without the copy option:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build --config Release -j \
  && cp -R build/JamSlicer_artefacts/Release/VST3/JamSlicer.vst3 ~/Library/Audio/Plug-Ins/VST3/ \
  && cp -R build/JamSlicer_artefacts/Release/AU/JamSlicer.component ~/Library/Audio/Plug-Ins/Components/
```

The build is universal (arm64 + x86_64). If Live doesn't show the AU, run `killall -9 AudioComponentRegistrar`
and rescan plug-ins in Live (Settings > Plug-Ins > Rescan).

### Windows: build and install into `C:\Program Files\Common Files\VST3`

Run from a **Developer PowerShell / x64 Native Tools prompt opened as Administrator** (writing to
Program Files needs admin rights):

```powershell
cmake -S . -B build -G "Visual Studio 17 2022" -A x64 -DJAMSLICER_COPY_AFTER_BUILD=ON
cmake --build build --config Release
```

Or copy manually:

```powershell
cmake --build build --config Release
xcopy /E /I /Y build\JamSlicer_artefacts\Release\VST3\JamSlicer.vst3 "C:\Program Files\Common Files\VST3\JamSlicer.vst3"
```

### Linux

```bash
sudo apt install libasound2-dev libx11-dev libxrandr-dev libxinerama-dev libxcursor-dev libxext-dev \
                 libfreetype-dev libfontconfig1-dev libgl1-mesa-dev
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DJAMSLICER_COPY_AFTER_BUILD=ON   # installs to ~/.vst3
cmake --build build -j
```

### Tests

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DJAMSLICER_BUILD_TESTS=ON
cmake --build build --target JamSlicerTests -j
./build/JamSlicerTests_artefacts/Release/JamSlicerTests
```

Feeds synthetic bass hits (A1, F#1, A2) plus a 5 ms click through the engine and checks: 3 slices
captured, click rejected, notes detected correctly, slice edges at zero, pre-roll before the attack,
audio passed through unmodified, naming template output, WAV round-trip in both bit depths with
ACID root-note metadata, and no-overwrite file naming.

## Parameters (automatable, saved with the Live set)

| Parameter | Range | Default | What it does |
|---|---|---|---|
| Threshold On | -60 to 0 dB | -24 dB | Detector level that starts a slice |
| Silence Floor | -80 to -12 dB | -50 dB | Level the signal must stay under to end a slice (always kept at least 3 dB below the threshold) |
| Hold / Tail Time | 20 to 2000 ms | 150 ms | How long the signal must stay under the floor before the slice closes |
| Pre-Roll | 1 to 50 ms | 10 ms | Audio taken from before the trigger point, so the attack is never clipped |
| Min Slice Length | 50 to 1000 ms | 80 ms | Shorter captures (clicks, pops) are discarded |
| Auto Fade / Zero-Cross | on/off | on | Snap edges to the nearest zero crossing (±3 ms) and apply a 2 ms cosine fade-in / 5 ms fade-out |
| Arm / Auto-Capture | on/off | off | Capture only while armed |

## How it works

```
Audio thread (processBlock)                       Worker thread                      Message thread
---------------------------                       -------------                      --------------
input ──► 60 s ring buffer (pre-allocated)
      ──► detector: peak env (1 ms atk / 50 ms rel)
          + HF env (2 kHz HPF, +6 dB weight)
      ──► state machine (idle / recording)
      ──► SliceEvent{start,trigger,end,bpm} ─AbstractFifo─► copy from ring
                                                          zero-cross + fades
                                                          peak / RMS / thumbnail
                                                          YIN pitch (LP 900 Hz) ──► slice list ──► table, rename, export, drag
output ◄── input (untouched) + audition voice ◄──────────────────────────────── raw pointer + generation counter
```

- **No locks or allocations on the audio thread.** The ring buffer and event queue are allocated in
  `prepareToPlay`. The worker polls the lock-free FIFO, so the audio thread doesn't even signal an event.
- **Audition** hands the audio thread a raw pointer; the message thread keeps the buffer alive and frees it
  only after two further audio blocks have started, so deleting a slice mid-preview is safe.
- **Slice end** is the last sample above the floor + 5 ms, so long hold times don't pad slices with silence.
- Continuous sound longer than 30 s is split into 30 s chunks.
- **Pitch** is a YIN estimate (25 to 1200 Hz) taken from 15 ms after the trigger, after a 900 Hz low-pass,
  so it reports the fundamental of growls and reeses rather than a harmonic. Unpitched hits show `--`.

## Naming and export

Template: `Prefix` `_Tag` `_<BPM>BPM` `_<Key>` `_<001>`, e.g. `Bass_Growl_140BPM_F#_001.wav`.

- Tag: None, Growl, Yoi, Squelch, Sub, Reese, Laser, FX or Custom (type your own).
- BPM is the host tempo when the slice was captured (falls back to the current tempo; dropped if unknown,
  e.g. in the Standalone app).
- Key is the detected note without octave; slices with no detected pitch skip it.
- **Bulk Rename Selected** applies the template to the checked slices in list order. Double-click a name to
  edit a single slice.
- **Export Selected** writes the checked slices on a background thread. Existing files are never overwritten
  (`_2`, `_3`... is appended). Each WAV carries RIFF INFO (title, genre/keywords = tag, software), an ACID
  chunk (one-shot, root note, tempo) and a `smpl` chunk (MIDI unity note).
- The export folder, template settings, bit depth and window size are saved in the plug-in state.
- **Select All / Clear All** tick or untick every row; **Delete Selected** removes the ticked rows.

## Drag and drop into Live

Drag any row (or a ticked group: dragging a ticked row drags every ticked slice) out of the plug-in window.
The WAVs are written to `~/Music/JamSlicer/Dragged Slices` (a persistent folder, not `/tmp`, so the Live set
keeps finding them) and handed to the OS as a native file drag.

## Notes / limitations

- Captured slices live in memory and are **not** saved with the Live set; export or drag them before closing.
- Supported layouts: mono in/out or stereo in/out.
