cmake_minimum_required(VERSION 3.22)

project(JamSlicer VERSION 1.0.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if (APPLE)
    # Universal binary for Apple Silicon + Intel. Override on the command line if needed.
    if (NOT CMAKE_OSX_ARCHITECTURES)
        set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "" FORCE)
    endif()
    set(CMAKE_OSX_DEPLOYMENT_TARGET "11.0" CACHE STRING "Minimum macOS version")
endif()

# ---------------------------------------------------------------------------
# JUCE
#   -DJUCE_PATH=/path/to/JUCE  -> use a local checkout
#   (default)                  -> FetchContent pulls JUCE 8 from GitHub
# ---------------------------------------------------------------------------
set(JUCE_PATH "" CACHE PATH "Optional path to a local JUCE 8 checkout")
set(JAMSLICER_JUCE_TAG "8.0.15" CACHE STRING "JUCE git tag to fetch when JUCE_PATH is empty")

if (JUCE_PATH)
    add_subdirectory(${JUCE_PATH} ${CMAKE_BINARY_DIR}/JUCE EXCLUDE_FROM_ALL)
else()
    include(FetchContent)
    set(FETCHCONTENT_QUIET OFF)
    FetchContent_Declare(JUCE
        GIT_REPOSITORY https://github.com/juce-framework/JUCE.git
        GIT_TAG        ${JAMSLICER_JUCE_TAG}
        GIT_SHALLOW    TRUE
        GIT_PROGRESS   TRUE)
    FetchContent_MakeAvailable(JUCE)
endif()

# Set -DJAMSLICER_COPY_AFTER_BUILD=ON to install the VST3/AU into the system plug-in folders
option(JAMSLICER_COPY_AFTER_BUILD "Copy plug-ins to the system plug-in folders after building" OFF)

juce_add_plugin(JamSlicer
    COMPANY_NAME                "JamSlicer Audio"
    COMPANY_WEBSITE             "https://example.com/jamslicer"
    BUNDLE_ID                   "com.jamslicer.jamslicer"
    PLUGIN_MANUFACTURER_CODE    Jmsl
    PLUGIN_CODE                 JSlc
    PRODUCT_NAME                "JamSlicer"
    VERSION                     ${PROJECT_VERSION}
    FORMATS                     VST3 AU Standalone
    IS_SYNTH                    FALSE
    NEEDS_MIDI_INPUT            FALSE
    NEEDS_MIDI_OUTPUT           FALSE
    IS_MIDI_EFFECT              FALSE
    EDITOR_WANTS_KEYBOARD_FOCUS TRUE
    VST3_CATEGORIES             Fx Analyzer
    AU_MAIN_TYPE                kAudioUnitType_Effect
    COPY_PLUGIN_AFTER_BUILD     ${JAMSLICER_COPY_AFTER_BUILD})

target_sources(JamSlicer PRIVATE
    Source/PluginProcessor.cpp
    Source/PluginEditor.cpp
    Source/DSP/TransientSliceEngine.cpp
    Source/Export/WavBatchExporter.cpp
    Source/UI/SliceListComponent.cpp)

target_include_directories(JamSlicer PRIVATE Source)

target_compile_definitions(JamSlicer PUBLIC
    JUCE_WEB_BROWSER=0
    JUCE_USE_CURL=0
    JUCE_VST3_CAN_REPLACE_VST2=0
    JUCE_REPORT_APP_USAGE=0
    JUCE_STRICT_REFCOUNTEDPOINTER=1)

target_link_libraries(JamSlicer
    PRIVATE
        juce::juce_audio_utils
        juce::juce_audio_formats
    PUBLIC
        juce::juce_recommended_config_flags
        juce::juce_recommended_lto_flags
        juce::juce_recommended_warning_flags)

# GCC: parallel LTO link (avoids the "serial compilation of LTRANS jobs" notes)
if (CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    target_compile_options(JamSlicer PUBLIC $<$<CONFIG:Release>:-flto=auto>)
    target_link_options(JamSlicer PUBLIC $<$<CONFIG:Release>:-flto=auto>)
endif()

# ---------------------------------------------------------------------------
# Headless DSP / export tests:  -DJAMSLICER_BUILD_TESTS=ON, then run JamSlicerTests
# ---------------------------------------------------------------------------
option(JAMSLICER_BUILD_TESTS "Build the headless engine/export test runner" OFF)

if (JAMSLICER_BUILD_TESTS)
    juce_add_console_app(JamSlicerTests PRODUCT_NAME "JamSlicerTests")
    target_sources(JamSlicerTests PRIVATE
        Tests/EngineTests.cpp
        Source/DSP/TransientSliceEngine.cpp
        Source/Export/WavBatchExporter.cpp)
    target_include_directories(JamSlicerTests PRIVATE Source)
    target_compile_definitions(JamSlicerTests PRIVATE JUCE_WEB_BROWSER=0 JUCE_USE_CURL=0)
    target_link_libraries(JamSlicerTests
        PRIVATE
            juce::juce_audio_formats
            juce::juce_events
        PUBLIC
            juce::juce_recommended_config_flags
            juce::juce_recommended_warning_flags)
endif()
