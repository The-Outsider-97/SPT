# Authoring and recovery guide

## Run the paired application

SPT shares the local server, rendering primitives and native storage implementation with SLAI. The required changes are in [SLAI #128](https://github.com/The-Outsider-97/SLAI/pull/128). This feature branch was tested with the companion at `17872162a2a8999455e47c1998c446e524432e38`.

To try the two branches without affecting an existing checkout, start in an empty directory. The SLAI branch includes its earlier editor. The following PowerShell commands retain that folder in the new checkout and put the separate SPT repository in its expected place.

```powershell
git clone --branch codex/spt-native-morph --single-branch https://github.com/The-Outsider-97/SLAI.git SLAI-preview
Set-Location SLAI-preview
Rename-Item -LiteralPath applications/spt -NewName spt_previous
git clone --branch codex/spt-assistant-review --single-branch https://github.com/The-Outsider-97/SPT.git applications/spt
python -m pip install fonttools matplotlib uharfbuzz
python -m applications.spt applications/spt/examples/morph-studio.spt
```

Use a working SLAI Python environment. Include `jsonschema` and `Pillow`. The built browser client is included. Node and TypeScript are needed only for development. Optional assistant features require their own dependencies. File-based recovery and drawing imports run locally.

## Morphing objects and text

Open [Form in motion](../examples/morph-studio.spt) and start the show. Advance twice on slide 1 for a block, circle and star. Slide 2 uses two clicks to turn a live O into a circle and then a live A. Advance to carry the A into a triangle on slide 3. The next transition moves three objects together by lineage. Use Back to rewind the transition.

### On one slide

1. Select the starting object. Open **Home → Morph to object** and pick the destination in the second thumbnail or its list. Alternatively, Shift-select the second object first and choose **Create Morph** in the timeline or Animation sequence. The blue boxes show the two endpoints. **Reverse morph** exchanges them.
2. Choose duration, easing, delay, repeat count and a trigger. The default **after previous** works for chains. Use **with previous** for simultaneous independent pairs. **On click** waits for the next presentation cue. **On entry** refers to slide time zero.
3. Pick **linear** for direct interpolation, **smooth** for cubic easing of the outline, or **preserve** to interpolate edge lengths and angles. Set the direction of rotation, relative pivot and RGB or Oklab colors. A quadratic path takes a bend offset and a cubic path takes start and end offsets in slide units. The existing motion-path editor can also animate either endpoint.
4. Choose **Preview pair** and drag the slider to inspect a pose. The preview status identifies fallback or hybrid frames. Enable **Show target before** or **Keep source after** only when both objects should be visible at those endpoints.
5. Choose **Add to timeline**. Both objects remain editable on the canvas. The destination becomes selected for the next link. Continue from B to C using **after previous**. Open **Edit morph** in Animation sequence or click a morph diamond on the timeline to revise it. Remove the track to keep just the authored objects.

A pair preview isolates the transformation. **Preview effects** and the timeline play the full sequence with delays, triggers and other properties. Changing an object's style, position or geometry updates subsequent evaluations. Partial clipboard copies omit links with a missing endpoint. Deleting a target removes the affected track and cross-slide links. Undo restores them.

### Guides and type

- **Auto** determines contour and vertex correspondence. Use 24, 48 or 96 for increasingly fine curve sampling.
- **Guided** shows each contour in local coordinates. Click a source and target point or type their zero-based contour numbers and normalized arc fractions, then choose **Anchor**. Keep the point order consistent around the contour. Pair holes with holes. For a route, choose **Link pair** to bind these controls to the two objects.
- **Manual** also lets you drag a source point or enter a local progress between 0 and 1 and relative X and Y offsets. **Add pose** inserts a sparse deformation key. For example, a Y offset of −0.1 lifts the selected point by a tenth of the moving box height. Choose an existing row to remove it. **Reset guides** clears the mapping after an incompatible edit.
- **Whole** treats the text as one composition. **Word** and **character** prioritize corresponding groups and stagger their local progress. **Custom** uses contour anchors. One text box with a single character is a convenient way to target a specific glyph. Ligatures can make multiple code points one glyph.

SPT reads locally installed OpenType outlines with fontTools and uses Matplotlib for font discovery. Install the companion dependencies, including uharfbuzz for shaping. The fallback handles simple runs, kerning, common ligatures and NFC normalization. Complex shaping without HarfBuzz, mixed bidirectional layout, unsupported fonts, empty outlines and unsafe mappings may use a labelled fade. Justified lines and some font embedding restrictions prevent outline extraction. No font files are embedded by the morph editor. Use fonts whose licenses allow your intended export. Embedded shape labels blend over their moving outline. Endpoint text remains editable and accessible.

### Between slides

Duplicate a slide, edit its objects, then choose **Transition → Effect → Morph** on the duplicate. Use **Preview** for the previous visible slide. **Morph pairs** lets you select a different source, including hidden slides. In a presentation, the actual route and current source state determine which links apply. A route preview uses the source after its builds finish and the incoming slide at the elapsed transition time.

For independent objects, select an object and choose **Transition → Link morph target**. Pick a destination slide and object. **Link pair** adds the association. Repeat for more pairs. Click a row to inspect or confirm it, choose different endpoints to replace a link, or use **Remove link**. **Exclude pair** keeps those objects out of automatic matching. **Include pair** makes them eligible again. Uncertain suggestions remain inactive until explicitly linked. A linked object hidden at the current cue stays in the list. Reversing a slide pair edits the opposite destination's transition. It leaves the original destination's transition intact.

**Preview pair** isolates the two selected objects. **Preview transition** shows all active matches, interpolated background and unmatched objects. Set unpaired entry and exit independently to fade, cut, hold, slide or zoom. Hold keeps the outgoing object until the end or delays the incoming object's appearance. **Save transition** commits one undoable edit. **Apply to all slides** carries shared settings, omitting object-specific links and guides on other slides.

### Distribution and accessibility

- Save as **SPT** to edit the original objects, timing and guides later. Older readers can reject the new required feature.
- **Web page** packages sampled paths and styles for offline playback. It omits speaker notes. The player samples morph motion at up to 60 Hz with per-route and total size budgets. Long transitions use fewer samples. Branches use the settled source segment. Skipping ahead in an unfinished segment can jump to that settled state.
- **PDF, PNG and static SVG** show authored objects, including both endpoints. **PowerPoint** keeps editable objects where supported, substitutes Fade for Morph transitions and omits object animation. Compound outlines retain the main outline in PPTX. Keep the original SPT file.
- Use **Reduce motion** for the live presentation. The offline player honors the system preference. Build order and navigation stay available. To minimize the first text-animation delay, preview the deck on the presentation machine before presenting.

See [tests, performance and known limits](VERIFICATION.md) and the [native contract](https://github.com/The-Outsider-97/SLAI/blob/17872162a2a8999455e47c1998c446e524432e38/src/utils/presentation_formats/README.md#object-morphs-and-slide-routes).

## Edit text on a slide

1. Insert a rectangle, triangle or ellipse. Single-click to select it. Double-click to type inside it. You can also use **Edit text** in its context menu or press **F2**.
2. Enter starts a paragraph. Standard selection, copy, paste and keyboard navigation work inside the editor. Click outside to commit or press Escape to cancel. A committed edit is undoable.
3. In **Objects**, set the text color separately from the shape fill and stroke. Set the font, weight, size, italic, underline, strikethrough, horizontal and vertical alignment, line spacing, paragraph gap, letter spacing, padding and wrapping.
4. Choose **Keep size**, **Scale** or **Auto fit** under **Resize**. Scale uses the smaller of the two dimension ratios. Auto fit shrinks the rendered block when it exceeds the padded frame. Choose clip, visible or scroll for overflow.

The text belongs to the shape. It follows selection, copying, grouping, rotation and playback. The inline text editor preserves formatting on unchanged parts of a run. Styling controls apply to the object. Standalone text retains its own editing workflow. Double-clicking an image still opens crop controls.

## Drop, organize and reuse artwork

Drop PNG, JPEG, GIF, WebP, BMP, static SVG or native SDRW onto the slide. Its highlighted border indicates the drop target. A single item is centered on the pointer where space allows. Multi-file drops form a grid. The initial fit preserves proportions and bounds the result to the slide. Undo removes the batch in one step. Valid files in a mixed drop are retained and rejected files are identified.

Select **Uploads** in the status bar to switch the left panel between slide thumbnails and the reusable collection. **Upload files** and drops into this panel add to the collection only. Search by name, filter by type and choose newest, name, type or recent use. Switch between grid and list. Preview shows dimensions, size and original name. Rename changes the library label. Click a thumbnail to insert centrally or drag it to a precise position. Edit the instance's alternative text in **Objects**.

Identical bytes occupy one local record. Each slide instance has a separate transform and the deck embeds its own source. Removing the library item leaves existing decks intact. Opening another person's deck does not import their assets into your local collection. Use the supplied [site plan](../examples/courtyard.svg) and [pavilion drawing](../examples/pavilion.sdrw) to try cross-deck reuse.

SDRW remains a native embedded drawing. SPT renders it through SLAI's vector exporter. A single supported line or polyline can expose an editable outline. Complex elevations retain their source geometry, units and layers and display as a composite. Use a drawing editor for changes to individual layers or constraints.

## Review a presentation

1. Open **Assistant** and choose the scope. **Selected objects** checks just the selected objects on the current slide. Use **Current slide** to include its title and speaker notes. Use **Whole deck** to include the presentation title, hidden slides and the rest of the presentation.
2. Select **Run all checks**, or choose an individual check. The sections fill independently. Select a location to open the corresponding slide, notes or object. A proofreading link highlights the reported word when the editor has a matching text field. For a locked object, the link focuses the lock control.
3. Review each replacement. Select the checkbox for a single suggestion or choose from the drop-down for multiple suggestions. **Select single suggestions** prepares a batch for review. **Apply selected** commits the choices together. You can also apply a single suggestion directly. **Ignore** lasts for the current deck and language in this editor window. **Reset ignored words** checks those words again.
4. Use **Undo** to reverse the entire batch. Any change expires earlier results. **Check again** refreshes the report. When you select different objects, start a new review from the ribbon.
5. Before exporting, use **Share → Review deck**. Check any hidden slides, descriptions and speaker notes you plan to include. Resolve warnings manually and reopen **Share** when ready. The privacy check reports concerns and never redacts the presentation.

For a document import, choose **Slides from a document**, then **Read document**. Use **Clear** to start with an empty selection. Expand **Preview speaker notes** to read text that would be shortened on the slide. **Add slides** inserts the selection as one undoable change. Only a pristine first slide can give way to an import. Existing notes and comments are preserved.

### What the checks cover

- Each language or privacy request accepts up to 10,000 nonblank text blocks and 200,000 characters. Narrow the scope if needed. The Privacy Agent receives batches of at most 128 blocks, adjusted to its configured input limit. Multiple matches of the same kind in one block share a finding. High counts, incomplete scans and skipped passages are flagged.
- Slide and privacy reports display up to 500 findings. Writer applies its own limit. The editor keeps up to four current import or correction proposals in memory. An edit, reopen or recovery invalidates old proposals, including a reopen with the same revision number.
- The history view withholds entries if verification fails. An accepted edit can succeed even when provenance recording fails. Check the status message for a warning. A locally recorded entry can also fail to reach the shared provenance store.

## Save and recover

Autosave is on by default. Select the save indicator or **Menu > Autosave**. An edit normally schedules a checkpoint after two quiet seconds. During continued changes the maximum interval defaults to one minute. Choose 30 seconds or 1, 5, 10, 15, 30 or 60 minutes. Choose 1–20 recovery versions per session, or turn off autosave or the startup prompt. The timer starts after a document edit commits. Text still in a field or an unfinished drag has no native revision yet.

| Action | Result |
| --- | --- |
| Ordinary launch, New, Open or Recover | A local recovery copy protects committed revisions. The original source remains separate. |
| Launch with a filename and `--autosave-file` | Allow SPT to update that file. A missing, redirected or externally changed file causes a save error. Use Save As to keep a separate copy. |
| Ctrl/Cmd+S or **Save .spt** | Commit pending edits, record a manual checkpoint and save to the authorized file or start a download. |
| **Save As** or **Download** | Export a separate copy. A browser download does not grant future write access to its destination. |

The save indicator identifies the destination, last successful time, unsaved edits, disabled saving or a failure. The browser may still ask about leaving when only a recovery copy exists. The local database lives under SPT's application data directory. Use `--data-dir` to choose another local workspace. Protect this directory like the original decks. Its contents are not encrypted.

After closing the app unexpectedly, reopen it with the same data directory. Select **Recover** for the newest intact revision, pick a dated revision, **Open last manual version**, or **Discard**. The latest valid choice skips an invalid checksum. Discard removes that session's history. A recovered presentation opens separately. Use **Save As** to keep it. The startup prompt filters sessions already covered by a manual save. **Menu > Recover presentation** lists earlier sessions as well.

## Record an animation

1. Select an unlocked object. Choose **Motion** or **Keyframe timeline** in **Animation sequence**. Expand the object's property rows.
2. Under **Timing, easing and anchors**, set duration, delay, trigger and repetitions. For a first example use three seconds and Absolute.
3. Choose a property, enter a time and value, then **Set key**. A new track starts with the authored value at its two ends. Set the final value at the duration first, then add intermediate states. A diamond selects a key. **Edit keyframes** records supported gestures and inspector edits at the playhead. Turn it off to edit the base object.
4. Drag interior keys, or specify **Move to (s)** and choose **Move key**. Duplicate inserts a key between neighbors. Delete removes an interior key. A two-key track can be removed entirely. Endpoints of longer tracks stay at offsets zero and one.
5. The selected key's easing applies toward the next key. Choose **Apply timing** to change timing or easing. For custom easing, drag the two controls or edit the four coordinates. Select **Play track** to isolate one property. Play, Pause, Stop and Restart operate on the sequence. Scrub or zoom to inspect details.

Use X and Y in points. Rotation is in degrees. **As entered** accepts full turns such as 720. Other choices constrain rotation to clockwise, counterclockwise or the shortest arc. Relative X, Y and rotation add to the base. Pivot coordinates use fractions of the object frame. The center is 0.5, 0.5. **Lock scale** links X and Y scale. Disable it for independent scaling. Use a value of 1 for the original size.

Enter colors as `#RRGGBB` or `#RRGGBBAA`. Oklab and RGB support transparency. Font-family changes switch at a key or blend two layers with **Crossfade fonts**. Enter true or false for italic, underline and strike. Fonts must be available on the playback device. The client falls back to Arial and the device's sans-serif family.

### Try the example

Open [Courtyard in motion](../examples/authoring-motion.spt). Edit the greeting on slide 1. On slide 2, select **Go**, open **Motion** and scrub the nine synchronized tracks. The position, scale and outline refer to one object.

| Time | Marker | Angle | Scale | Color | Outline |
| --- | --- | --- | --- | --- | --- |
| 0 s | A | 0° | 100% | Blue | Initial |
| 1 s | B | 45° | 120% | Purple | Narrower |
| 2 s | C | 180° | 80% | Red | Expanded |
| 3 s | D | 360° | 100% | Green | Final |

On slide 3, preview the marker's smooth route over the embedded elevation. Drop the example sources on a new slide, reuse them in another deck and wait for the recovery timestamp. Restart to try the recovery flow.

### Edit outlines and motion paths

**Vertices** works on rectangles, triangles, existing outlines and compatible native drawing components. Shift-select points. Drag with snapping or hold Alt to bypass it. X and Y use fractions of the local frame. Select **Move** to apply coordinates. Before recording, **Split edge**, **Remove vertex** and **Curve handle** change compatible shape geometry. Curve handle cycles through quadratic, cubic and straight segments. Drag the orange handles. During recording, point identities, count and handle structure remain fixed. Incompatible or collapsing outlines are rejected.

**Motion path** uses the object's original position as the first point. Drag to add waypoints, move a waypoint or bend the route with its handles. Select a straight polyline, classic curve, smooth interpolating curve, quadratic or cubic Bézier, circular or elliptical leg, or freehand path. Two opposite half-orbits form a complete loop. Adjust freehand smoothing, sharp corners, per-leg duration, easing, waits, orientation, reverse direction, return and repeat as needed.

Constant distance equalizes travel within a leg before easing. Use linear easing for even speed along that leg. To keep the same speed across legs, give longer legs proportionally more time. The editor previews click cues in sequence. Present mode waits for actual clicks. Reduced motion keeps cue order and resolves each triggered effect to its final state.

See [verification, export limitations and implementation details](VERIFICATION.md).
