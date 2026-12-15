#pragma once

#include "PluginProcessor.h"
#include "UI/JamSlicerLookAndFeel.h"

#include <juce_gui_basics/juce_gui_basics.h>

namespace jamslicer
{

/**
    Scrollable table of captured slices.

    Columns: [x] | # | Play | Waveform | Name | Note | Length | Delete
    Rows can be dragged out of the plugin window (see JamSlicerAudioProcessorEditor::
    shouldDropFilesWhenDraggedExternally) - the drag description carries the slice ids.
*/
class SliceListComponent final : public juce::Component,
                                 public juce::TableListBoxModel,
                                 private juce::ChangeListener,
                                 private juce::Timer
{
public:
    enum ColumnIds { colCheck = 1, colIndex, colPlay, colWave, colName, colNote, colLength, colDelete };

    static constexpr const char* dragPrefix = "JamSlicerSlices";

    explicit SliceListComponent (JamSlicerAudioProcessor&);
    ~SliceListComponent() override;

    void resized() override;
    void paint (juce::Graphics&) override;

    // Bulk actions
    void setAllChecked (bool shouldBeChecked);
    void deleteChecked();
    std::vector<SampleSlicePtr> getCheckedSlices() const;
    std::vector<SampleSlicePtr> getSlicesForIds (const juce::Array<juce::var>& ids) const;
    int getNumSlices() const noexcept        { return (int) rows.size(); }
    void refreshFromProcessor();

    /** Called whenever slices are added/removed/checked/renamed (for the preview label etc.). */
    std::function<void()> onContentChanged;

    // TableListBoxModel
    int getNumRows() override;
    void paintRowBackground (juce::Graphics&, int row, int w, int h, bool selected) override;
    void paintCell (juce::Graphics&, int row, int columnId, int w, int h, bool selected) override;
    juce::Component* refreshComponentForCell (int row, int columnId, bool selected, juce::Component* existing) override;
    void cellDoubleClicked (int row, int columnId, const juce::MouseEvent&) override;
    void deleteKeyPressed (int lastRowSelected) override;
    void returnKeyPressed (int lastRowSelected) override;
    juce::var getDragSourceDescription (const juce::SparseSet<int>& selectedRows) override;
    juce::String getCellTooltip (int row, int columnId) override;

    // Used by the cell components
    SampleSlicePtr getSliceAtRow (int row) const;
    void togglePreview (int row);
    void deleteRow (int row);
    void notifyContentChanged()              { if (onContentChanged) onContentChanged(); }
    JamSlicerAudioProcessor& getProcessor()  { return processor; }

private:
    void changeListenerCallback (juce::ChangeBroadcaster*) override;
    void timerCallback() override;

    JamSlicerAudioProcessor& processor;
    juce::TableListBox table { "Slices", this };
    std::vector<SampleSlicePtr> rows;
    int lastPreviewId = -1;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (SliceListComponent)
};

} // namespace jamslicer
