# QGISRed — Developer Internals

> **Audience**: QGISRed plugin developers.
> Internal design decisions and implementation patterns that are not obvious from reading
> the code alone.

---

## 1. Layer lifecycle — why layers must never be removed

On Windows, OGR opens shapefiles with `FILE_SHARE_READ | FILE_SHARE_WRITE` (not exclusive).
This means another process can overwrite the file contents while QGIS has it open — and QGIS
will see the new content after a `reloadData()` call.

However, **deleting a file and creating a new one at the same path creates a new inode**.
Any process that had the original file open gets a *zombie handle* — the directory entry is
gone but the old data persists until all handles close.  QGIS layers pointing to the zombie
inode lose their CRS (`.prj` gone) and appear as `(null)` in the legend.

**Rule**: never call `QgsProject.instance().removeMapLayer()` on a QGISRed layer unless the
layer file is also being permanently deleted.  Instead, overwrite the file in-place and call
`reloadData()`.

---

## 2. In-place overwrite vs. delete + recreate

| Operation | inode preserved? | QGIS handle valid? | Safe pattern |
|-----------|:-:|:-:|---|
| `shutil.copy2(src, dst)` (dst exists) | **Yes** | **Yes** | ✓ Use this |
| `open(dst, 'wb').write(...)` | **Yes** | **Yes** | ✓ |
| `os.replace(src, dst)` | No (new inode at dst) | No | ✗ |
| `os.rename(src, dst)` | No (new inode at dst) | No | ✗ |
| `os.remove(dst)` + new file at same path | No | No | ✗ |

`shutil.copy2` opens the destination with `CREATE_ALWAYS` on Windows, which **truncates and
rewrites the existing file without changing its inode**.  Existing OGR handles remain valid.

---

## 3. Core reload helpers

Both live in `tools/utils/qgisred_layer_utils.py` → `QGISRedLayerUtils`.

### `_findLayerByPath(layerPath)`

Returns the open `QgsVectorLayer` whose source file matches `layerPath`, or `None`.
Used internally whenever a reload or post-reload action needs a reference to the layer.

### `_tryReloadExistingLayer(layerPath)`

Calls `_findLayerByPath`, and if a match is found, runs:
```python
layer.dataProvider().reloadData()
layer.updateExtents()
layer.triggerRepaint()
return True   # False if not found
```

Called by `openLayer()`, `openTreeLayer()`, `openIsolatedSegmentsLayer()`.
Returns `True` → file was reloaded in-place, no new `QgsVectorLayer` created.
Returns `False` → layer not open yet, caller opens it fresh.

---

## 4. Post-reload style refresh

`reloadData()` refreshes the underlying OGR data but **does not update the renderer**.
For layers whose style is computed from the actual data values (e.g. categorized renderers),
the style must be re-applied after every reload so that new values are reflected in the
legend.

### Current case: sector layers

Sector layers (hydraulic / demand) use a **categorized renderer** built from the unique
values of the `Class` field (demand) or `SubNet` field (hydraulic).  Each DLL run can
produce a different set of sectors, so the renderer must be rebuilt on every reload.

`openLayer()` handles this transparently: when `_tryReloadExistingLayer()` returns `True`
and `sectors=True`, it immediately calls `setSectorsStyle(layer)` on the reloaded layer.

```python
# Inside openLayer(), after _tryReloadExistingLayer() returns True:
if sectors:
    existingLayer = self._findLayerByPath(layerPath)
    if existingLayer is not None:
        styling.setSectorsStyle(existingLayer)
return
```

### Generalising to other layer types

If a future layer type also needs post-reload style work, the right place is the same
pattern inside `openLayer()` — add an `elif` branch for the new flag (e.g. `issues`,
`results`, or a new one).  If the number of cases grows, consider replacing the individual
boolean flags with an enum or a `post_reload` callback parameter so callers can inject
arbitrary post-reload logic without modifying `openLayer()` itself.

---

## 5. Layer types and their file movement patterns

### Network (input) layers — `sections/layer_management_section.py`

The DLL writes to its own work folder (`QGISRed_work_*`, see §14) and, when the call returns a
commit result (`commit`, `shps`, `commit^…`, `commit/shps…`), copies it into `projectDir` itself
using in-place overwrite (same inode). Python never passes or reads that folder.
`openElementsLayers()` detects each layer as already open and calls `_reloadOpenLayer()`.

### Issues layers — `sections/layer_management_section.py` → `runOpenTemporaryFiles()`

DLL writes `*_Issues.*` files to `projectDir` root.
Python moves them to `projectDir/Issues/` using `shutil.copy2()` + `os.remove()` (NOT
`os.rename` or `os.replace`, which would create a new inode at the destination).
`openIssuesLayers()` → `openLayer()` → `_tryReloadExistingLayer()` reloads in-place.

```python
# Correct pattern
shutil.copy2(src, dst)   # overwrite in-place at destination, preserving inode
os.remove(src)           # remove the source temp file
```

### Sector layers (hydraulic / demand)

DLL writes `*_HydraulicSectors.*` / `*_DemandSectors.*` to `projectDir` root.
Python moves them to `projectDir/Queries/` using `shutil.copy2()` + `os.remove()`.
`openSectorLayers()` → `openLayer(..., sectors=True)` → `_tryReloadExistingLayer()` +
`setSectorsStyle()` (see §4).

### Tree and Isolated Segments layers — `sections/tools_section.py`

DLL writes to its work folder and copies in-place to `projectDir` on the commit result, like any
other network edit; Python then moves the sector files to `projectDir/Queries/`.
`openTreeLayers()` / `openIsolatedSegmentsLayers()` → `_tryReloadExistingLayer()`.

### Result layers — `ui/analysis/qgisred_results_dock.py`

`GISRed.Compute()` works like any other call: the DLL writes the result shapefiles to its work folder
and copies them in-place into `projectDir/Results/` before returning `True` (not a commit result, so
it does not go through the project-root copy). The only Python part is the canvas freeze:
- `simulationProcess()` freezes the canvases, calls `GISRed.Compute(projectDir, networkName)` and
  unfreezes them in a `finally`. The call blocks the Qt thread, so the freeze costs nothing visible
  and covers the DLL's copy over shapefiles that the open result layers are reading.
- `openLayerResults()` reloads existing layers via `_tryReloadExistingLayer()` or opens fresh

`openAllResults()` calls `openAllResultsProcess()` **directly** (no remove step).
`openLayerResults()` always calls `prepareResultFields()` on the layer regardless of whether
it was newly opened or reloaded, because the DLL only writes base fields — time-series fields
are added by Python.

---

## 5b. Stale spatial indexes — `.qix` after an in-place overwrite

`_tryReloadExistingLayer()` (§3) and the results reload in `qgisred_results_dock.py`
(§5) both call `reloadData()` on a shapefile just overwritten in place, but neither one
touches a sidecar spatial index (`.qix`). GDAL does not update a `.qix` incrementally —
a copy of it built for a previous feature count/order/extent can make the renderer
silently skip features that are still very much in the file, until the index is rebuilt
or QGIS is restarted. QGIS itself never creates a `.qix`; building one is always an
explicit user action (Layer Properties > Source > "Create Spatial Index"), so this only
bites a project where the user (or a prior version of this plugin) built one at some
point.

`tools/utils/qgisred_spatial_index_rebuilder.py` handles it: `maybeRebuildSpatialIndex(path)`,
called right after every `reloadData()` on a shapefile written in place, is a no-op unless
that path already had a `.qix` — nothing is indexed that was not indexed before. If one
existed, it drops the stale `.qix`/`.sbn`/`.sbx` synchronously (GDAL will just scan the
file unindexed on the next read, which is always correct, only slower on very large
layers) and queues a background `QgsTask` that rebuilds it via raw GDAL (`osgeo.ogr`,
never a `QgsVectorLayer` — nothing Qt may be touched off the main thread).

A reload landing while a rebuild for that same path is still in flight does not delete
anything (the file may be mid-write; deleting it under GDAL is not safe and not
possible on Windows) — it is queued and replayed the moment the in-flight build's
`on_finished` callback fires, so a rapid string of DLL runs collapses to one rebuild at
a time instead of racing.

---

## 6. Group visibility — automatic activation via `getOrCreateNestedGroup`

### Goal

Whenever layers are loaded into a group (Inputs, Results, Queries/Tree, Issues…), the
QGIS legend should automatically:
- **Show** the group that just received layers (and all its ancestors).
- **Hide** its sibling groups at the same level.

For example, opening a Tree result should show `NetworkName → Queries → Tree: X` and
hide `Inputs`, `Results`, and `Issues` at the network level.

### Implementation

The visibility logic is baked into `getOrCreateNestedGroup()` in
`tools/utils/qgisred_layer_utils.py`.  After resolving or creating each group along the
path, it applies visibility to all groups at that level **from path index 1 onwards**
(index 0 is the network root or a top-level group that is never hidden):

```python
if i > 0:
    for sibling in currentParent.children():
        if isinstance(sibling, QgsLayerTreeGroup):
            sibling.setItemVisibilityChecked(sibling == foundGroup)
```

Because every `open*Layers()` method calls `getOrCreateNestedGroup()` before opening
layers, this fires automatically with no extra code at call sites.

### Why index 0 is excluded

`path[0]` is the network root group (e.g. `"Network987"`).  A project can have multiple
networks loaded simultaneously, so hiding sibling network groups would be wrong.  The
rule only applies from the first child level downwards (`i > 0`).

### Callers that do NOT use `getOrCreateNestedGroup`

`getOrCreateGroup(name)` is a thin wrapper that looks up a single group by name within
the current network root.  It does **not** apply visibility logic.  It is used only by
methods that need a group reference for purposes other than immediately loading layers
into it (e.g. `activeInputGroup()`, `getResultGroup()`).  Do not add visibility side
effects there.

---

## 6b. Render order — backdrop themes below the network

### Goal

Demand Builder sector themes are filled polygons. Wherever the user keeps them in the
legend — and the top of their group is the natural place — they must be **painted under**
the network instead of covering it.

### Implementation

QGIS renders the layer tree bottom-up unless the project carries a *custom layer order*:
the flat list the **Layer Order** panel edits, first entry drawn on top. That order is
independent of the tree, which is exactly what is needed here.

`applyBackdropRenderOrder()` in `tools/utils/qgisred_layer_utils.py` rebuilds it:

```python
order     = tree order, top first        # findLayers(), NOT layerOrder()
backdrops = layers whose qgisred_identifier is in BACKDROP_LAYER_IDENTIFIERS
position  = one past the last Inputs layer
root.setCustomLayerOrder(rest[:position] + backdrops + rest[position:])
root.setHasCustomLayerOrder(True)
```

Three decisions worth keeping:

- **Built from the tree, never from the previous custom order.** Feeding the result back
  into itself would let the two drift apart as layers come and go.
- **Not stored.** Nothing needs saving: a project reopened without the order (a network
  with no `.qgs`, where it does not persist) settles back into place at the next layer
  operation. It is also skipped when the order already reads that way, so opening a layer
  does not redraw the canvas or dirty the project for nothing.
- **After the last Inputs layer, not at the end of the list.** Whatever the user keeps
  below the network — a base map, typically — must stay below the backdrop.

Switching the order back off is guarded by the project entry `QGISRed/CustomLayerOrder`,
written only when this plugin sets one: a custom order the user built in the panel
themselves is never undone.

### Where it fires

`layersAdded` / `layersRemoved` → `runLayerOrderChanged()` in `LayerManagementSection`,
which defers the work one event-loop turn: `layersAdded` fires from `addMapLayer`, and the
plugin adds the tree node itself right afterwards, so reading the tree at signal time
would miss the layer that caused the call. The `_backdropOrderPending` flag collapses a
batch — opening a project, say — into a single pass.

---

## 7. Centralized DLL result handling — `processCsharpResult`

Every DLL call returns a string. `processCsharpResult` in
`sections/layer_management_section.py` is the single method that interprets that string
and triggers the appropriate layer-opening flow.

### Return values and their meaning

| Return value | Meaning |
|---|---|
| `"True"` | Operation succeeded; show optional success message. No layers to open. |
| `"False"` | Silent no-op (caller may show a specific message before calling). |
| `"Cancelled"` | User cancelled in the DLL dialog. No-op. |
| `"commit"` | Network changed; reload all input layers. |
| `"shps"` | New query/result shapefiles ready; open the appropriate layer group. |
| `"commit/shps"` | Both of the above. |
| anything else | Error message; displayed via `pushMessage(level=2)`. |

### Signature

```python
def processCsharpResult(self, b, message, layerType="issues", onOpenLayers=None):
```

- `message` — shown via `pushMessage(level=3)` only when `b == "True"` and message is non-empty.
- `layerType` — controls which flag is set when `b` is `"shps"` or `"commit/shps"`:
  - `"issues"` (default) → `hasToOpenIssuesLayers = True`
  - `"sectors"` → `hasToOpenSectorLayers = True`
  - `"connectivity"` → `hasToOpenConnectivityLayers = True`
- `onOpenLayers` — optional callback that replaces `runOpenTemporaryFiles()` as the
  layer-opening step. Used by operations whose files land in a non-standard folder
  (e.g. Tree and IsolatedSegments write to `Queries/`, not `projectDir`).

### Flow

```
processCsharpResult(b, ...)
  └─ sets hasToOpen* flags
  └─ if any flag set:
       layerOperationInProgress = True
       onOpenLayers()  OR  runOpenTemporaryFiles()
         ├─ move *_Issues.* → Issues/          [if hasToOpenIssuesLayers]
         ├─ openElementLayers() + setExtent()  [if hasToOpenNewLayers]
         ├─ openIssuesLayers()                 [if hasToOpenIssuesLayers]
         ├─ openConnectivityLayer()            [if hasToOpenConnectivityLayers]
         └─ move *Sectors.* → Queries/ + openSectorLayers()  [if hasToOpenSectorLayers]
         └─ layerOperationInProgress = False
     else:
       layerOperationInProgress = False
```

### Operations that bypass `processCsharpResult` (by design)

`IsolatedSegments` and `Tree` have an interactive point-selection state (`"Select"`)
that must be handled before any result dispatch.  Their pattern is:

```python
if resMessage in ("False", "Cancelled"):
    return
if resMessage == "Select":
    # activate map tool
    return
# For "shps" and errors, clean up tool state then:
self.processCsharpResult(resMessage, "", onOpenLayers=self.runLoadIsolatedSegmentLayers)
```

`AnalysisOptions` pre-processes the `"True:units text"` response to extract the units
label before normalising to `"commit"` and calling `processCsharpResult`.

---

## 8. `layerOperationInProgress` flag

`runLegendChanged` is connected to QGIS's `layerTreeRoot().layerOrderChanged` and
`nameChanged` signals.  When any layer is added to the legend (even during an in-place
reload that adds a layer for the first time), these signals fire and `runLegendChanged`
would call `defineCurrentProject()` and `updateMetadata()` in the middle of the
layer-opening operation.

`layerOperationInProgress` guards against this:

```python
def runLegendChanged(self):
    if self.isUnloading:
        return
    if not self.layerOperationInProgress:
        self.defineCurrentProject()
        ...
        self.updateMetadata()
```

`processCsharpResult` sets it to `True` before opening layers and `runOpenTemporaryFiles`
(or the custom `onOpenLayers` callback) resets it to `False` when done.
When no layers need to be opened, `processCsharpResult` resets it to `False` immediately.

`openRemoveSpecificLayers` (Layer Management dialog) also sets it to `True` before its
own remove+reopen sequence.

---

## 9. `runTask` — where it is still used

`QGISRedLayerUtils.runTask(A, B)` runs `A()` synchronously then schedules `B()` via
`QTimer.singleShot(0, B)`.

The DLL result flow (§7) no longer uses it — all open calls are direct.  It survives
in two places:

| Call site | A | B | Why kept |
|-----------|---|---|---|
| `openRemoveSpecificLayers` | `removeLayers` | `openSpecificLayers` | Layer Management dialog explicitly removes layers before reopening with a different CRS or set |
| `openSpecificLayers` | `openSpecificLayersProcess` | `setExtent` | Defers extent zoom until after layers are rendered |

---

## 10. QLR mechanism — removed

`saveProjectAsQLR()` / `loadProjectFromQLR()` saved all open QGISRed layers to `.qlr` files
before a DLL operation, then restored them afterwards.  It was used to preserve layer styles
when layers were removed and re-opened.

This mechanism was **removed** because:
1. Layers are no longer removed, so their state (style, CRS, attribute table) is preserved
   automatically.
2. `loadProjectFromQLR()` called `removePluginLayers()` internally, which removed **all**
   QGISRed layers (including result layers) as a side effect of loading input layers.
3. The QLR snapshot was taken after the DLL had written new files, so any zombie-handle CRS
   corruption was baked into the `.qlr` and restored upon load.

---

## 11. Adding a new DLL operation — checklist

1. DLL writes output to the work folder (`TemporalFolder` in `NativeAOT.cs`), not directly to `projectDir`.
   The export wraps its result in `CommittedToNative`, so a commit result copies it into `projectDir`
   in-place; a regression test fails if an export that uses the folder does not. The folder is emptied at
   the start of each call (except `Field_Data`, the pending field-data session).
   The Python wrapper of such a call carries `@freezesCanvases` (`tools/dependencies/_canvas_guard.py`): the
   copy overwrites shapefiles that open layers are reading, and a render job hitting them mid-copy crashes
   QGIS. `test_canvas_guard.py` lists which wrappers must and must not carry it; add the new one there.
2. Python moves derived files (Issues, Queries) to their subfolder with `shutil.copy2()` + `os.remove()`.
3. Call the appropriate `open*Layers()` method — it uses `_tryReloadExistingLayer()` internally.
4. Do **not** call `removeLayers()` / `removeMapLayer()` before step 2.
5. Do **not** use `runTask(remove..., open...)` — call the open method directly.
6. If the layer uses a data-driven style (categorized, graduated…), add a post-reload style
   refresh inside `openLayer()` following the pattern in §4.

## 12. Style database — why QGIS never opens the tracked file

`qgisred_symbology_style.db` is the QGIS style database behind the fixed pipe material
colors (`materialColors`) and the ramps and palettes the Legends dialog offers. It is built
by `scripts/build_style_db.py`, a developer tool.

`registerStyleDatabaseInProject()` lists it in the Style Manager, and from that moment QGIS
keeps the SQLite file **open for the whole session**. On Windows an open file cannot be
renamed or replaced, so if QGIS opened the file git tracks, `git pull` would fail while QGIS
runs. Hence two separate lives:

```
CHECKOUT                                        RELEASE
defaults/qgisred_symbology_style.db.bak         (absent — MakeZip.bat leaves it out)
    │  ensureStyleDatabase()
    │  copy2 to .new + os.replace, per plugin load
    ▼
defaults/qgisred_symbology_style.db             <install>/defaults/qgisred_symbology_style.db
    gitignored (*.db), so locking it costs           deployed by the dependencies installer,
    nothing                                          outside any checkout — opened where it lies
```

`styleDatabasePath()` picks between them by asking whether the `.bak` is there. The same
file also lives in the C# repository under `GISRed.Resources/Defaults`, which is what the
three installers deploy; the name must stay identical on both sides.

Rules:

1. Everything resolves the database through `QGISRedStylingUtils.styleDatabasePath()`.
   `developmentStyleDatabasePath()` is the tracked `.bak`, and only `ensureStyleDatabase()`
   should ever name it.
2. The `.bak` extension is not decoration: `.gitignore` carries `*.db`, so the regenerated
   working copy stays invisible to git — and a plain `.db` under `defaults/` would silently
   stop being tracked.
3. `MakeZip.bat` excludes both files **by exact name**, in `$exFile`. Never exclude them by
   the `.bak` extension: the ~30 shipped styles in `defaults/layerStyles` are `.qml.bak` and
   must go in the ZIP.
4. The working copy is rewritten on every plugin load with no date comparison, because it is
   derived and holds nothing of the user's. `os.replace` is what makes that safe: it fails
   rather than writing under a handle another QGIS instance still holds, the staged file is
   removed, and a warning goes to the log so the refresh does not look like a change that did
   not take. Never swap it for a plain `shutil.copy2` onto the destination — SQLite on Windows
   opens with `FILE_SHARE_READ | FILE_SHARE_WRITE`, so that copy would *succeed* and corrupt
   the other instance's page cache. The staged file carries the pid so two instances reloading
   at once cannot write over each other.
5. `unload()` calls `unregisterStyleDatabaseFromProject()` so this QGIS releases its own handle.
   Without it a plugin reload could never refresh the working copy — not because of the *other*
   instance, but because this one still had the .db open. Reloading with a second instance open
   still cannot refresh: no process can make another close its handle. That is a restart.
6. `registerStyleDatabaseInProject()` prunes before it adds. `QgsProjectStyleSettings` has
   `writeXml`/`readXml`, so a project carries the style database paths of whichever machine
   saved it — a checkout, another install root, another user's home. None resolve elsewhere,
   and the list is only ever appended to, so a project travelling between machines would
   collect one dead entry per machine. Prune by file name, leave databases that are not ours
   alone, and do not rewrite an unchanged list: that would mark the project dirty on open.
7. Moving the database into the installers couples it to their release cadence: a new ramp or
   a changed material color now needs an installer release, not just a plugin one. If that
   ever bites, the fix is to stop excluding the `.bak` from the ZIP — the checkout branch
   above already takes precedence over the installer's copy.

### Tags — what the Legends dialog reads from it

Every ramp and palette carries two tags, written by `scripts/build_style_db.py`: the broad
one (`Ramps` / `Palettes`, for the Style Manager) and its **kind**, which is what the Colors
list of the Legends dialog is built from.

| Kind tag | Given to | How colors reach the classes |
|---|---|---|
| `2 colors Ramps`, `3 colors Ramps`, `More than 3 colors Ramps` | gradient ramps, by their number of stops | sampled evenly end to end |
| `Interpolated Palettes` | palettes for numeric legends | distributed over the classes, first and last colors always kept |
| `Sequential Palettes` | palettes for free categories | handed out in the order they are declared, starting over when they run out |
| `Labeled Palettes` | palettes whose colors are named after values | each class takes the color labeled with its value |

A ramp's kind is counted from its stops at run time, so it cannot disagree with its tag; a
palette's kind only exists as a tag (`QGISRedStylingUtils.colorRampKind`), and an untagged
palette counts as Interpolated. A label lists every spelling of its value separated by commas
(`"CI, FG, FF"`), matched without regard to case; `NULL` stands for a missing value.

The constants live in `qgisred_styling_utils.py` (`RAMP_KINDS`, `PALETTE_KINDS`) and are
spelled exactly like the tags. One function, `rampClassColor`, turns (ramp, kind, class
value, class index, class count) into a color. Both the dialog and the replay of a saved
strategy go through it — before that they each had their own rule and a saved palette came
back with different colors than the dialog had shown. A saved strategy only names its ramp;
the kind is looked up again on load, so strategies saved before kinds existed keep working.

`tests/test_style_database_tags.py` fails if a ramp or palette is left without exactly one
kind, or if a name that saved strategies may refer to disappears.

### If the plugin is ever allowed to write to it

Today the runtime only reads: `getMaterialColorFromDb()` does a `SELECT`, `findColorRamp()`
and the Legends dialog do `load()` + `colorRamp()`. Nothing calls `addColorRamp`,
`addSymbol` or `tagSymbol`. That is why two QGIS instances cannot interfere: SQLite allows
unlimited concurrent readers.

Writing changes that. SQLite still will not lose or corrupt writes — it serializes them and
returns `SQLITE_BUSY` on contention — but `QgsStyle` loads the whole catalog into memory on
`load()` and never notices what another process writes afterwards. A long-lived `QgsStyle`
(the Legends dialog keeps one in `self.style`) therefore acts on a stale list, and a delete
or rename resolved against it can drop an entry the other instance had just added.

If user-writable ramps are ever needed, in order of preference:

1. **Keep the shipped database read-only and put the user's own entries somewhere else** —
   QGIS's default style (already the fallback in `findColorRamp()`) or a separate
   `<QGISRedFolder>/layerStyles` database. Content that ships and data the user owns should
   not share a file. This keeps the concurrency question from arising at all.
2. If a shared writable database is genuinely required: enable WAL on it, and never hold a
   writable `QgsStyle` open across user interaction — open, write, close, and reload the
   catalog before each write so no decision is taken on a stale list.

---

## 13. Style files — where they are looked up, and in which unit

`QGISRedStylingUtils.setStyle` resolves a layer's `.qml` in three places, first hit wins:

1. `<project>/layerStyles/{Network}_{Name}.qml`, then `{Name}.qml` — what *Save → To Project…* writes
2. `<QGISRedFolder>/layerStyles/{Name}.qml` — *Save → To Global…*
3. `<plugin>/defaults/layerStyles/{Name}.qml.bak` — shipped

### Forcing a reset of a family after an incompatible change

When a factory style changes in a way that breaks a saved `.qml` (not just makes it look
different — a field the saved recipe references no longer exists, a key colour changes
meaning, ...) there is normally no way to tell: `setStyle` serves whatever it finds first
in the cascade above, saved or not, however old.

Every `.qml` carries a `qgisred_style_version` customProperty stamped with the plugin
version that wrote it (`QGISRedStylingUtils.stampStyleVersion`, called when the Legends
dialog saves a style and when `applyCategorizedRenderer` regenerates the cached colours of
a Material-coloured thematic map). Shipped `.qml.bak` files need no stamp: their effective
version is always whatever plugin is installed.

`_FORCED_STYLE_RESET` (in `qgisred_styling_utils.py`) is the per-family minimum version
table. **When a release breaks a family:**

1. Add `"<family>": "<release version>"` to `_FORCED_STYLE_RESET`, keyed lowercase with no
   underscores — the same form `setStyle`/`setSavedStyle` normalize to internally (e.g.
   `"linkfricfactor"`, never `"LinkFricFactor"` or `"Link_FricFactor"`).
2. From that version on, any project or global `.qml` with no stamp or an older one is
   ignored as if it didn't exist: `setStyle` falls through to the shipped default,
   `setSavedStyle` falls through to the computed look (families with no shipped file, like
   demand sectors), `resolveStylePath` (thematic maps) falls through the same way.
3. Don't add an entry for a cosmetic change (a colour, a line width): the normal cascade
   already handles that correctly, and forcing a reset would throw away a customization
   that was still valid.
4. Never remove a published entry — once it ships it stays forever; whoever opens a
   project with a style from that era still needs the jump.

### What an opened `.qgz` restyles

The style a layer carries inside the `.qgz` is not a `.qml`, so the table above never sees
it. When the plugin version stored in the project (`QGISRed/plugin_version`) differs from
the running one, `_collectOpenSnapshot` lists the Inputs layers to restyle through
`setStyle`, and what it lists depends on the version the project was saved with
(`QGISRedStylingUtils.familiesToRestyle`):

- Saved before `SELECTIVE_RESTYLE_FROM_VERSION` (0.19.0) or with no version: every Inputs
  layer, as it always was.
- Saved from that version on: only the families of `_FORCED_STYLE_RESET` whose floor is
  newer than the saved version. The look a user gave any other family inside the `.qgz`
  survives an update.

**Consequence for whoever changes a shipped style:** from 0.19.0 on, a change to a
`.qml.bak` only reaches the projects that already exist if its family is registered in
`_FORCED_STYLE_RESET` with the release that ships it. An unregistered change reaches new
projects and projects without a style of their own, not the layers already stored in a
`.qgz`. A cosmetic change you do not want to push onto existing projects is exactly the
one you leave unregistered.

### The project folder is the project **root**

Tool outputs keep their data in a sub-folder (`Issues/Connectivity`, `Queries/Trees`, …) and
build their `QGISRedLayerUtils` on it. The styling utils used to inherit that folder and
probed `<sub-folder>/layerStyles`, where nothing is ever saved: project styles were silently
ignored for connectivity, sectors, isolated segments, trees and the Demand Builder reopen,
while global ones worked. `QGISRedLayerUtils` now takes the project root as a fourth
argument and `_styling()` is built on it. **Any new opener working on a sub-folder must pass
the root.** Deriving it by stripping a known sub-folder was rejected: trees and issues are
not in `LAYER_TYPE_CONFIG`, demand sectorizations use dynamic folders, and Demand Builder
themes can live outside the project.

### The name asked for must be the name saved

The Legends dialog derives the file name from the layer identifier
(`getStyleNameForIdentifier`); `openLayer` passes its own. They have to reduce to the same
thing (underscores are stripped, case is ignored). Connectivity once drifted — the runtime
asked for `ConnectivityLinks` while the dialog and the only shipped file said `ConnectLinks`,
so not even the shipped default loaded — and both now use `CONNECTIVITY_STYLE_NAME`.
`tests/test_tool_output_style_lookup.py` holds a parity table per tool family that catches
the next drift.

### One project style per tree

Every tree shares the identifiers `qgisred_tree_links` / `qgisred_tree_nodes`, and all of
them live flat in `Queries/Trees` as `{Network}_{Tree}_Links.shp`. Their project style
carries the tree name as a suffix — `{Network}_treelinks_{Tree}.qml` — through
`setStyle(..., variant=treeName)`; the global and shipped styles stay common to every tree.
The tree name is read from the **file name** (`QGISRedLayerUtils.treeNameFromLayerPath`),
never from the Layers-panel group, which the user can rename. The style of a removed tree is
left alone, so a tree recomputed under the same name gets it back.

### One project style per Demand Builder theme

The Layer Manager's auxiliary themes share one identifier per type
(`qgisred_demandbuilder_consumptionpoints` / `_demandlinks` / `_sectors`) and live flat in
`Auxiliary Layers/DemandBuilder` as `{Network}_DemandBuilder_{Type}[_{Theme}].shp`. Their style is
the type's QML (`DemandBuilderConsumptionPoints`, `DemandBuilderDemandLinks`, `DemandBuilderSectors`:
a legend by `Category` on the QGIS default symbol, shipped with no classes; the files keep the empty
`categories` and `symbols` elements QGIS omits on save and needs on load, or the renderer comes back as
a single symbol) and the project copy carries the theme name —
`{Network}_demandbuildersectors_{Theme}.qml` — through `setStyle(..., variant=themeName)`; global and
shipped styles stay common to every theme of the type. The theme is read from the **file name**
(`parseLayerPath`), never from the layer name, which is translated once loaded; an unnamed theme
(the Demands Manager's own) has no suffix. For these layers `setDemandBuilderStyle` keeps the label
visibility the file says (`keepLabelVisibility`) and then completes the loaded style
(`completeDemandBuilderStyle`, also run by the Legend Editor's Load): the `Category` values of the
data become the missing classes, orange `Uncategorized` first and a hue hashed from each value as the
look was programmed, classes saved in the file keep their colour; the consumption points label is
pointed at the layer's own base demand column (`pointLabelToBaseDemand`, the user can rename it);
and the label colour rule is rebuilt so labels match their class. A theme created empty shows no
class until it is reopened with data, as before.

### Result styles are generated, and named by units and quality kind

`defaults/layerStyles/Node*.qml.bak` and `Link*.qml.bak` are written by
`scripts/build_result_styles.py` from two symbol templates (`scripts/result_style_templates/`)
and one table of classes that follows the Results Panel spec: five classes in the EPANET
colours (`QGISRed EPANET Results` palette), the first class from the spec minimum to the
lower threshold and the last up to the maximum, labels `< 15`, `15 < 30`, `> 50`. Edit the
table, run the script; `tests/test_result_styles.py` fails when a shipped file drifts from it.

The dock asks `setStyle` for `resultStyleName(element, variable)`: variables whose thresholds
depend on the unit system carry an `SI` / `US` suffix (`NodePressureSI`, `LinkVelocityUS`,
`LinkHeadLossSI`), and the Quality column takes the style of its kind (`NodeChlorine` when the
chemical label reads as chlorine, else `NodeChemical`; `NodeTrace`; `NodeAge`). The reopen path
and the Legends dialog derive the same name, so a project style saved for Age never shows for
chlorine. Because of that, `readOptions()` runs before `openProjectInQgis()`, and the render
cache key carries the unit system and the quality kind.

Head, Demand, Flow, Reaction rate and non-chlorine chemicals have no fixed thresholds: their
files carry a `qgisred_legend_strategy` (Pretty Breaks, 5 classes, the results palette) that
`applyStrategyFromLayer` replays on every load, with open first/last classes and the editor's
labels; the five classes inside the file are placeholders. Status is a rule renderer of three
`LIKE` groups (Open, Active, Closed), which the rule parser reads as categories.

The Pressure styles give the class below zero a white 2.5 mm junction. `readStyleBaseSizes`
records that as `junctionRatios` relative to the smallest class, and `applySymbolScaleFactors`
scales each rule by its ratio; `applyNullStyle` clones the grey no-value symbol from the last
class, never the first.

Demand, Flow, the quality kinds, Velocity, the headlosses and the friction factor start with a grey (`#808080`) class `0` for the exact zeros, apart from the lighter grey of the no-value rule. A graduated range [0, 0] does not survive `convertFromRenderer`, which reads ranges as (lower, upper] and leaves the first with no lower bound, so `applyNullStyle` rewrites that rule as `>= 0 AND <= 0` and makes the next class give up the zeros (`isolateZeroClass`); what lies below zero stays in the first coloured class. The Pretty Breaks styles flag it with `zeroClass` in their strategy, next to `negativeClass`, and the replay keeps both in front of the computed classes. Nothing of this lives in the style database.

### Every size is in millimetres

Shipped styles used to mix pixels and millimetres, so the same number in the Legends dialog
meant different thicknesses from one layer to the next. They are all millimetres now
(`tests/test_style_millimeters.py` refuses a `Pixel` unit in any `.qml.bak`). A style the
user saved earlier is brought over when it is loaded, keeping its look
(`convertRendererSizesToMillimeters`: 25.4/96 per pixel, 25.4/72 per point, including the
numbers inside the matching data-defined size expression). A marker line reports its
marker's size as its `width()`, so its width is never converted nor set directly — that same
quirk is why the Legends swatch must not call `symbol.setWidth()`.

The swatch draws symbols at the size the map draws them. `QgsSymbolButton` renders its icon
at the screen's *physical* dpi while the canvas uses the *logical* one unless "respect screen
dpi" is on, so the preview is scaled by `mapDpi() / swatchDpi()`; without that a millimetre
is not the same pixels in both.

---

## 14. Session temp folders — how leftovers are cleaned up

Each QGIS session creates its own folders under `%TEMP%`, all through
`tools/utils/qgisred_temp_folders.py`:

| Folder | Created by | Holds | Removed |
|---|---|---|---|
| `QGISRed_dll_*` | `copyDependencies()` | Copy of the DLLs that `ctypes` loads, so the originals (installed or rebuilt during development) stay free | Never by the session that loaded it; see below |
| `QGISRed_work_*` | The DLL, on first use (`SessionTempFolder.cs`) | Scratch output the DLL writes (imports, validations, default values…) | `unload()` → `GISRed.TemporalFolderRelease()` |

### Why the DLL folder outlives its session

A library loaded with `ctypes` is never unloaded, and Windows refuses to delete a loaded
library. A Plugin Reload therefore copies the DLLs to a **new** `QGISRed_dll_*` folder and
loads that one; the previous copy stays loaded, unused, until QGIS exits. That is what lets
a rebuilt DLL be picked up without restarting QGIS, and it is also why the folder can only be
deleted by a later session.

### How the cleanup knows a folder is free

`createSessionTempFolder()` (and `SessionTempFolder.Create` in the DLL, for the work folder:
keep the `QGISRed_work_` prefix and the `.owner` format in sync; `SessionTempFolderTests` pins
them) writes `<folder>.owner` next to the folder, holding the PID of the QGIS process. It sits beside the folder, never inside it: the work folder
is copied file by file into the project, and a marker inside would end up in
`Results/`.

On every start, `removeTempFolders()` → `removeStaleTempFolders()` scans `QGISRed_*` in
`%TEMP%` and deletes a folder only when nobody can be using it:

| Folder state | Decision |
|---|---|
| `.owner` names a process that is no longer running | Deleted, with its `.owner` |
| `.owner` names a running process (this session after a reload, or another QGIS open at the same time) | Kept |
| No `.owner`, created less than 2 minutes ago | Kept: its `.owner` may still be being written |
| No `.owner` (older plugin versions) and `GISRed.QGISRed.dll` cannot be deleted | Kept intact: some process still runs from it, and deleting the rest would break it |
| No `.owner`, older, nothing locked | Deleted |

A folder left behind by a killed or crashed QGIS (where `unload()` never ran) is thus
removed by the next start. PIDs are reused, so a dead session's PID may match an unrelated
live process; the folder then simply waits for that process to end. The check can only err
towards keeping a folder, never towards deleting one in use.

Do not reintroduce a registry written in `unload()` (the old `dllTempFolders.dat`): it
missed every session that ended without `unload()`, which is how `%TEMP%` piled up dozens of
DLL copies (~110 MB each). A leftover `dllTempFolders.dat` is deleted on start.

## 15. Picking on the map in the middle of Properties or Tree

`EditElements` (Properties) and `Tree` return `"Select"` and the DLL keeps their state (working scenario,
dialog size, view model) in statics until the call comes back with the picked point. Nothing runs in the DLL
meanwhile, but another QGISRed tool could, and it would read or write the project under that state.

`PendingSelectSection` closes that gap: `beginPendingSelect(toolKey, reopen)` disables every action in
`self.actions` except the one of the select tool, and `endPendingSelect()` puts back only what it disabled. It is
called when the DLL answers `"Select"` and ended at the start of `runProperties` / `runTree`, whichever
way they are reached. If the user leaves the select tool for another map tool (`mapToolSet`), the dialog is
reopened with an empty point (`runProperties("")`, `runTree(False)`): the DLL still has its state.

A new multi-call dialog that waits for a pick must do the same.
