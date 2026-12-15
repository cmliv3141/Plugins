cmake_minimum_required(VERSION 3.22)

project(HyperComb VERSION 1.0.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if (MSVC)
    # Static runtime so the .vst3 has no VC++ redistributable dependency.
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()

option(HYPERCOMB_COPY_AFTER_BUILD "Copy the built plug-ins into the system plug-in folders (may need admin rights)" OFF)

# ---------------------------------------------------------------------------
# JUCE 8: use ./JUCE if present (git clone), otherwise fetch it automatically.
# ---------------------------------------------------------------------------
set(HYPERCOMB_JUCE_TAG "8.0.18-security" CACHE STRING "JUCE git tag to fetch")

if (EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/JUCE/CMakeLists.txt")
    add_subdirectory(JUCE)
else()
    include(FetchContent)
    FetchContent_Declare(JUCE
        GIT_REPOSITORY https://github.com/juce-framework/JUCE.git
        GIT_TAG        ${HYPERCOMB_JUCE_TAG}
        GIT_SHALLOW    ON)
    FetchContent_MakeAvailable(JUCE)
endif()

set(HYPERCOMB_FORMATS VST3 Standalone)
if (APPLE)
    list(APPEND HYPERCOMB_FORMATS AU)
endif()

juce_add_plugin(HyperComb
    COMPANY_NAME                "HyperComb Audio"
    PRODUCT_NAME                "HyperComb"
    BUNDLE_ID                   "com.hypercombaudio.hypercomb"
    PLUGIN_MANUFACTURER_CODE    Hcmb
    PLUGIN_CODE                 Hyc1
    FORMATS                     ${HYPERCOMB_FORMATS}
    IS_SYNTH                    FALSE
    NEEDS_MIDI_INPUT            TRUE
    NEEDS_MIDI_OUTPUT           FALSE
    IS_MIDI_EFFECT              FALSE
    EDITOR_WANTS_KEYBOARD_FOCUS FALSE
    VST3_CATEGORIES             Fx Filter Distortion
    AU_MAIN_TYPE                kAudioUnitType_MusicEffect
    COPY_PLUGIN_AFTER_BUILD     ${HYPERCOMB_COPY_AFTER_BUILD})

target_sources(HyperComb PRIVATE
    Source/PluginProcessor.cpp
    Source/PluginEditor.cpp
    Source/Parameters.cpp)

target_include_directories(HyperComb PRIVATE Source)

target_compile_definitions(HyperComb PUBLIC
    JUCE_WEB_BROWSER=0
    JUCE_USE_CURL=0
    JUCE_VST3_CAN_REPLACE_VST2=0
    JUCE_VST3_EMULATE_MIDI_CC_WITH_PARAMETERS=0
    JUCE_DISPLAY_SPLASH_SCREEN=0)

target_link_libraries(HyperComb
    PRIVATE
        juce::juce_audio_utils
        juce::juce_dsp
    PUBLIC
        juce::juce_recommended_config_flags
        juce::juce_recommended_lto_flags
        juce::juce_recommended_warning_flags)

# ---------------------------------------------------------------------------
# Optional offline smoke test (loads the built VST3 and renders the editor).
#   cmake -B build -DHYPERCOMB_BUILD_TESTS=ON
# ---------------------------------------------------------------------------
option(HYPERCOMB_BUILD_TESTS "Build the HostTest smoke-test console app" OFF)
if (HYPERCOMB_BUILD_TESTS)
    juce_add_console_app(HostTest PRODUCT_NAME "HostTest")
    target_sources(HostTest PRIVATE Tests/HostTest.cpp)
    target_compile_definitions(HostTest PRIVATE
        JUCE_PLUGINHOST_VST3=1 JUCE_WEB_BROWSER=0 JUCE_USE_CURL=0)
    target_link_libraries(HostTest PRIVATE
        juce::juce_audio_processors juce::juce_gui_basics
        juce::juce_recommended_config_flags juce::juce_recommended_warning_flags)
    add_dependencies(HostTest HyperComb_VST3)
endif()
