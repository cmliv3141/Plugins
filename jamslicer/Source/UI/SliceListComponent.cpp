#include "UI/SliceListComponent.h"

namespace jamslicer
{

namespace
{
    //==============================================================================
    /** Base for all per-row widgets: remembers which row it currently represents. */
    struct RowCell
    {
        explicit RowCell (SliceListComponent& o) : owner (o) {}
        virtual ~RowCell() = default;
        void setRow (int r) { row = r; update(); }
        virtual void update() {}

        SliceListComponent& owner;
        int row = -1;
    };

    struct CheckCell final : public juce::Component, public RowCell
    {
        explicit CheckCell (SliceListComponent& o) : RowCell (o)
        {
            addAndMakeVisible (toggle);
            toggle.setTooltip ("Include in bulk rename / export / drag");
            toggle.onClick = [this]
            {
                if (auto s = owner.getSliceAtRow (row))
                {
                    s->checked = toggle.getToggleState();
                    owner.notifyContentChanged();
                }
            };
        }

        void update() override
        {
            if (auto s = owner.getSliceAtRow (row))
                toggle.setToggleState (s->checked, juce::dontSendNotification);
        }

        void resized() override   { toggle.setBounds (getLocalBounds().withSizeKeepingCentre (24, 24)); }

        juce::ToggleButton toggle;
    };

    struct PlayCell final : public juce::Component, public juce::SettableTooltipClient, public RowCell
    {
        explicit PlayCell (SliceListComponent& o) : RowCell (o)
        {
            setRepaintsOnMouseActivity (true);
            setTooltip ("Audition through the plug-in output");
        }

        void paint (juce::Graphics& g) override
        {
            using namespace juce;
            const auto s = owner.getSliceAtRow (row);
            const auto playing = s != nullptr && owner.getProcessor().getPreviewingSliceId() == s->id;
            auto b = getLocalBounds().toFloat().withSizeKeepingCentre (26.0f, 26.0f);

            g.setColour (playing ? jamslicer::Colours::accent : jamslicer::Colours::panelLight.brighter (isMouseOver() ? 0.15f : 0.0f));
            g.fillEllipse (b);

            g.setColour (playing ? jamslicer::Colours::background : jamslicer::Colours::text);
            auto icon = b.reduced (8.5f);

            if (playing)
            {
                g.fillRect (icon);
            }
            else
            {
                Path tri;
                tri.addTriangle (icon.getX() + 1.5f, icon.getY(), icon.getX() + 1.5f, icon.getBottom(),
                                 icon.getRight() + 1.0f, icon.getCentreY());
                g.fillPath (tri);
            }
        }

        void mouseUp (const juce::MouseEvent& e) override
        {
            if (e.mouseWasClicked())
                owner.togglePreview (row);
        }
    };

    struct NameCell final : public juce::Label, public RowCell
    {
        explicit NameCell (SliceListComponent& o) : RowCell (o)
        {
            setEditable (false, true, false);
            setFont (juce::FontOptions (14.0f));
            setColour (juce::Label::textColourId, jamslicer::Colours::text);
            setColour (juce::Label::textWhenEditingColourId, jamslicer::Colours::text);
            setColour (juce::Label::backgroundWhenEditingColourId, jamslicer::Colours::background);
            setColour (juce::Label::outlineWhenEditingColourId, jamslicer::Colours::accent);
            setTooltip ("Double-click to rename");
            setInterceptsMouseClicks (false, true);    // clicks / drags go to the row; double-click opens the editor

            onTextChange = [this]
            {
                if (auto s = owner.getSliceAtRow (row))
                {
                    const auto cleaned = NamingTemplate::sanitise (getText());
                    s->customName = cleaned.isNotEmpty() ? cleaned : s->customName;
                    setText (s->customName, juce::dontSendNotification);
                    owner.notifyContentChanged();
                }
            };
        }

        void update() override
        {
            if (auto s = owner.getSliceAtRow (row))
                setText (s->customName, juce::dontSendNotification);
        }
    };

    struct DeleteCell final : public juce::Component, public juce::SettableTooltipClient, public RowCell
    {
        explicit DeleteCell (SliceListComponent& o) : RowCell (o)
        {
            setRepaintsOnMouseActivity (true);
            setTooltip ("Delete this slice");
        }

        void paint (juce::Graphics& g) override
        {
            auto b = getLocalBounds().toFloat().withSizeKeepingCentre (12.0f, 12.0f);
            g.setColour (isMouseOver() ? jamslicer::Colours::record : jamslicer::Colours::textDim);
            g.drawLine ({ b.getTopLeft(), b.getBottomRight() }, 2.0f);
            g.drawLine ({ b.getTopRight(), b.getBottomLeft() }, 2.0f);
        }

        void mouseUp (const juce::MouseEvent& e) override
        {
            if (e.mouseWasClicked())
            {
                // Defer: deleting the row destroys this component.
                juce::Component::SafePointer<juce::Component> safe (this);
                const auto r = row;
                auto* o = &owner;
                juce::MessageManager::callAsync ([safe, r, o] { if (safe != nullptr) o->deleteRow (r); });
            }
        }
    };

    template <typename CellType>
    juce::Component* reuseOrCreate (SliceListComponent& owner, juce::Component* existing, int row)
    {
        auto* cell = dynamic_cast<CellType*> (existing);

        if (cell == nullptr)
        {
            delete existing;
            cell = new CellType (owner);
        }

        cell->setRow (row);
        return cell;
    }
}

//==============================================================================
SliceListComponent::SliceListComponent (JamSlicerAudioProcessor& p) : processor (p)
{
    addAndMakeVisible (table);
    table.setRowHeight (40);
    table.setMultipleSelectionEnabled (true);
    table.setOutlineThickness (0);
    table.setColour (juce::ListBox::backgroundColourId, Colours::panel);

    auto& header = table.getHeader();
    using F = juce::TableHeaderComponent::ColumnPropertyFlags;
    const int fixed = F::visible | F::notResizable | F::notSortable;
    const int resizable = F::visible | F::resizable | F::notSortable;

    header.addColumn ("",          colCheck,  34,  34,  34,  fixed);
    header.addColumn ("#",         colIndex,  40,  40,  40,  fixed);
    header.addColumn ("",          colPlay,   44,  44,  44,  fixed);
    header.addColumn ("Waveform",  colWave,   200, 80,  -1,  resizable);
    header.addColumn ("Name",      colName,   200, 100, -1,  resizable);
    header.addColumn ("Note",      colNote,   70,  50,  120, resizable);
    header.addColumn ("Length",    colLength, 80,  60,  120, resizable);
    header.addColumn ("",          colDelete, 36,  36,  36,  fixed);
    header.setStretchToFitActive (true);
    header.setPopupMenuActive (false);

    processor.addChangeListener (this);
    refreshFromProcessor();
    startTimerHz (15);
}

SliceListComponent::~SliceListComponent()
{
    processor.removeChangeListener (this);
}

void SliceListComponent::resized()   { table.setBounds (getLocalBounds()); }

void SliceListComponent::paint (juce::Graphics& g)
{
    g.fillAll (Colours::panel);
}

void SliceListComponent::refreshFromProcessor()
{
    const auto previousCount = rows.size();
    rows = processor.getSlices();
    table.updateContent();

    if (rows.size() > previousCount)
        table.scrollToEnsureRowIsOnscreen ((int) rows.size() - 1);

    table.repaint();
    notifyContentChanged();
}

void SliceListComponent::changeListenerCallback (juce::ChangeBroadcaster*)
{
    refreshFromProcessor();
}

void SliceListComponent::timerCallback()
{
    // Repaint play buttons when an audition starts/ends on the audio thread.
    const auto id = processor.getPreviewingSliceId();

    if (id != lastPreviewId)
    {
        lastPreviewId = id;
        table.repaint();
    }
}

//==============================================================================
SampleSlicePtr SliceListComponent::getSliceAtRow (int row) const
{
    return juce::isPositiveAndBelow (row, (int) rows.size()) ? rows[(size_t) row] : nullptr;
}

void SliceListComponent::togglePreview (int row)
{
    if (auto s = getSliceAtRow (row))
    {
        if (processor.getPreviewingSliceId() == s->id)
            processor.stopPreview();
        else
            processor.startPreview (s->id);

        table.repaint();
    }
}

void SliceListComponent::deleteRow (int row)
{
    if (auto s = getSliceAtRow (row))
        processor.removeSlices ({ s->id });
}

void SliceListComponent::setAllChecked (bool shouldBeChecked)
{
    for (auto& s : rows)
        s->checked = shouldBeChecked;

    table.updateContent();
    table.repaint();
    notifyContentChanged();
}

void SliceListComponent::deleteChecked()
{
    std::vector<int> ids;
    for (auto& s : rows)
        if (s->checked)
            ids.push_back (s->id);

    if (! ids.empty())
        processor.removeSlices (ids);
}

std::vector<SampleSlicePtr> SliceListComponent::getCheckedSlices() const
{
    std::vector<SampleSlicePtr> result;
    for (auto& s : rows)
        if (s->checked)
            result.push_back (s);
    return result;
}

std::vector<SampleSlicePtr> SliceListComponent::getSlicesForIds (const juce::Array<juce::var>& ids) const
{
    std::vector<SampleSlicePtr> result;
    for (auto& s : rows)
        if (ids.contains (s->id))
            result.push_back (s);
    return result;
}

//==============================================================================
int SliceListComponent::getNumRows()   { return (int) rows.size(); }

void SliceListComponent::paintRowBackground (juce::Graphics& g, int row, int w, int h, bool selected)
{
    const auto s = getSliceAtRow (row);
    auto c = (row % 2 == 0) ? Colours::panel : Colours::panel.brighter (0.03f);

    if (selected)
        c = c.overlaidWith (Colours::accent.withAlpha (0.14f));

    g.fillAll (c);

    if (s != nullptr && s->checked)
    {
        g.setColour (Colours::accent);
        g.fillRect (0, 0, 3, h);
    }

    g.setColour (Colours::outline.withAlpha (0.6f));
    g.drawHorizontalLine (h - 1, 0.0f, (float) w);
}

void SliceListComponent::paintCell (juce::Graphics& g, int row, int columnId, int w, int h, bool)
{
    const auto s = getSliceAtRow (row);
    if (s == nullptr)
        return;

    g.setFont (juce::FontOptions (14.0f));

    switch (columnId)
    {
        case colIndex:
            g.setColour (Colours::textDim);
            g.drawText (juce::String (s->captureIndex), 0, 0, w, h, juce::Justification::centred);
            break;

        case colWave:
        {
            auto area = juce::Rectangle<float> (0.0f, 0.0f, (float) w, (float) h).reduced (4.0f, 5.0f);
            g.setColour (Colours::background.withAlpha (0.6f));
            g.fillRoundedRectangle (area, 3.0f);

            const auto midY = area.getCentreY();
            const auto halfH = area.getHeight() * 0.5f;
            const auto n = SampleSlice::thumbnailPoints;
            const auto colW = area.getWidth() / (float) n;

            g.setColour (Colours::accentAlt.withAlpha (0.9f));

            for (int i = 0; i < n; ++i)
            {
                const auto top = midY - s->thumbMax[(size_t) i] * halfH;
                const auto bot = midY - s->thumbMin[(size_t) i] * halfH;
                g.fillRect (area.getX() + (float) i * colW, top, juce::jmax (1.0f, colW), juce::jmax (1.0f, bot - top));
            }
            break;
        }

        case colNote:
            g.setColour (s->noteName.isNotEmpty() ? Colours::accent : Colours::textDim);
            g.setFont (juce::FontOptions (14.0f).withStyle ("Bold"));
            g.drawText (s->noteName.isNotEmpty() ? s->noteName : juce::String ("--"), 0, 0, w, h, juce::Justification::centred);
            break;

        case colLength:
            g.setColour (Colours::text);
            g.drawText (juce::String (juce::roundToInt (s->durationMs)) + " ms", 0, 0, w - 6, h, juce::Justification::centredRight);
            break;

        default:
            break;
    }
}

juce::Component* SliceListComponent::refreshComponentForCell (int row, int columnId, bool, juce::Component* existing)
{
    if (! juce::isPositiveAndBelow (row, (int) rows.size()))
    {
        delete existing;
        return nullptr;
    }

    switch (columnId)
    {
        case colCheck:   return reuseOrCreate<CheckCell>  (*this, existing, row);
        case colPlay:    return reuseOrCreate<PlayCell>   (*this, existing, row);
        case colName:    return reuseOrCreate<NameCell>   (*this, existing, row);
        case colDelete:  return reuseOrCreate<DeleteCell> (*this, existing, row);
        default:         break;
    }

    jassert (existing == nullptr);
    return nullptr;
}

void SliceListComponent::cellDoubleClicked (int row, int columnId, const juce::MouseEvent&)
{
    if (columnId == colName)
        if (auto* label = dynamic_cast<juce::Label*> (table.getCellComponent (columnId, row)))
            label->showEditor();
}

void SliceListComponent::deleteKeyPressed (int)
{
    std::vector<int> ids;
    const auto selected = table.getSelectedRows();

    for (int i = 0; i < selected.size(); ++i)
        if (auto s = getSliceAtRow (selected[i]))
            ids.push_back (s->id);

    table.deselectAllRows();
    processor.removeSlices (ids);
}

void SliceListComponent::returnKeyPressed (int lastRowSelected)
{
    togglePreview (lastRowSelected);
}

juce::var SliceListComponent::getDragSourceDescription (const juce::SparseSet<int>& selectedRows)
{
    // Dragging a checked row drags every checked slice; otherwise just the selected rows.
    bool anySelectedChecked = false;

    for (int i = 0; i < selectedRows.size(); ++i)
        if (auto s = getSliceAtRow (selectedRows[i]))
            anySelectedChecked = anySelectedChecked || s->checked;

    juce::Array<juce::var> ids;

    if (anySelectedChecked)
    {
        for (auto& s : rows)
            if (s->checked)
                ids.add (s->id);
    }
    else
    {
        for (int i = 0; i < selectedRows.size(); ++i)
            if (auto s = getSliceAtRow (selectedRows[i]))
                ids.add (s->id);
    }

    if (ids.isEmpty())
        return {};

    auto* obj = new juce::DynamicObject();
    obj->setProperty ("type", dragPrefix);
    obj->setProperty ("ids", ids);
    return juce::var (obj);
}

juce::String SliceListComponent::getCellTooltip (int row, int columnId)
{
    const auto s = getSliceAtRow (row);

    if (s == nullptr)
        return {};

    if (columnId == colNote && s->pitchHz > 0.0f)
        return juce::String (s->pitchHz, 1) + " Hz";

    if (columnId == colWave || columnId == colIndex || columnId == colLength)
        return "Peak " + juce::String (juce::Decibels::gainToDecibels (s->peak), 1) + " dBFS, RMS "
             + juce::String (juce::Decibels::gainToDecibels (s->rms), 1) + " dBFS. Drag out to Ableton / desktop.";

    return {};
}

} // namespace jamslicer
