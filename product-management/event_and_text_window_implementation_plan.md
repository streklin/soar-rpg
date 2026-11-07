# Implementation Plan: Interactive Event Perception & Text Window Bridge Enhancement

**Date**: 2026-11-05  
**Document**: `product-management/event_and_text_window_implementation_plan.md`  
**Status**: Approved & In Progress

---

## 1. Context & Objective

Enhance the bi-directional bridge between **RPG Maker MZ** (`js/plugins/SoarLink.js`) and the **Soar Cognitive Architecture** (`soar_bridge/sml_manager.py`, `soar_bridge/server.py`) so that the Soar agent has perceptual awareness of and interaction capabilities with:

1. **Visible Interactive Events**:
   - Detect whether there are active, non-erased, interactive events within the agent's 5x5 perception grid (radius 2).
   - Provide the event names, coordinates (`^x`, `^y`), relative offsets (`^dx`, `^dy`), and metadata (`^id`, `^note`) directly under `io.input-link` (`^event <e>`).
2. **Text Window Perception (NPC / Event Dialogue)**:
   - Detect when RPG Maker's message window (`Window_Message` / `$gameMessage`) is displaying text.
   - Provide `^text-window <tw>` on `io.input-link` with `^status <"open" | "closed">`, `^speaker <string>`, and `^text <string>`.
3. **Output-Link Interaction Commands**:
   - Support `^interact` on `io.output-link` to trigger an interactive event at/facing the player (or at specified target coordinates).
   - Support `^advance-text` on `io.output-link` to dismiss or advance an open dialogue window.

---

## 2. Architecture & Working Memory Specification

### 2.1 Input-Link Additions (`io.input-link`)

```text
(state <s> ^io.input-link <il>)
(<il> ^step-id <int>
      ^my-location <c00>
      ^cell_<dx>_<dy> <cell>
      ^boundary <bnd>
      ^interactive-events-present <"true" | "false">
      ^event <ev1>
      ^text-window <tw>)

# For each visible interactive event in the 5x5 perception grid:
(<ev1> ^id <int>
       ^name <string>
       ^note <string>
       ^x <int>
       ^y <int>
       ^dx <int>
       ^dy <int>)

# Text Window status (always present on input-link):
(<tw> ^status <"open" | "closed">
      ^speaker <string>
      ^text <string>)
```

#### Event Visibility & Interactivity Criteria in RPG Maker MZ:
An event on `$gameMap` is included if:
1. Its position $(x, y)$ lies within the $(2R + 1) \times (2R + 1)$ perception window centered on `$gamePlayer`.
2. `!event._erased` and `event._pageIndex >= 0` (has an active page meeting conditions).
3. `event._trigger` is in `[0, 1, 2]` (Action Button `0`, Player Touch `1`, or Event Touch `2`).
4. `event.list()` has executable commands (`list.length > 1`).

#### Text Window Detection Criteria in RPG Maker MZ:
- **Open**: `$gameMessage.hasText()` is true, or `SceneManager._scene._messageWindow` is open/paused displaying text.
- **Text Extraction**: Captures `$gameMessage.allText()` (or the active `Window_Message._textState` buffer) and `$gameMessage.speakerName()`.
- **Real-Time Change Trigger**: In addition to movement steps, `SoarLink.js` monitors changes in visible events and text window state on each frame (`Scene_Map.prototype.update` / `Game_Player.prototype.update`) and immediately dispatches a `grid_update` when dialogue opens, changes page, or closes, or when an event is erased/spawned.

---

### 2.2 Output-Link Additions (`io.output-link`)

#### Command 4: Advance / Dismiss Text Window (`^advance-text`)
```text
(state <s> ^io.output-link <ol>)
(<ol> ^advance-text <at>)
```
- **RPG Maker Execution**: Fast-forwards current text rendering if still typing, clears pause/wait flags on `Window_Message`, and terminates/advances the message page so the game interpreter continues.

#### Command 5: Interact with Event (`^interact`)
```text
(state <s> ^io.output-link <ol>)
(<ol> ^interact <int>)
```
*(Optional attributes on `<int>`: `^x <target_x> ^y <target_y>` or `^direction <dir>`)*
- **RPG Maker Execution**:
  - Checks for interactive events on the current tile (`checkEventTriggerHere([0, 1, 2])`) or the tile the player is facing (`checkEventTriggerThere([0, 1, 2])`).
  - If `^x` and `^y` are provided and adjacent to the player, turns toward `(x, y)` and starts the event at `(x, y)`.

---

## 3. Step-by-Step Implementation Phases

### Phase 1: RPG Maker Plugin (`js/plugins/SoarLink.js`)
1. Add `getVisibleInteractiveEvents(radius)` to scan the 5x5 perception area for interactive events and extract `{ id, name, note, x, y, dx, dy, trigger }`.
2. Add `getTextWindowState()` to inspect `$gameMessage` and `SceneManager._scene._messageWindow`, returning `{ status: "open"|"closed", speaker: "...", text: "..." }`.
3. Include `events` and `text_window` in the `getPerceptionGrid()` payload.
4. Add state-change detection (`checkAndSendStateUpdate()`) so that opening/updating/closing a text window or erasing an event immediately sends an updated perception state to Soar even when the player is standing still.
5. Implement `advance-text` / `dismiss-text` and `interact` commands in `_dispatchCommand()`.

### Phase 2: Python SML Manager (`soar_bridge/sml_manager.py`)
1. Initialize `^interactive-events-present "false"` and `^text-window` (`^status "closed"`, `^speaker "none"`, `^text "none"`) on `io.input-link`.
2. Maintain a list of active event WME identifiers (`self.event_wmes`). On each `update_grid()` call, rebuild/update `^event` WMEs on `io.input-link` and update `^interactive-events-present`.
3. Update `^text-window` attributes (`^status`, `^speaker`, `^text`) whenever they change.
4. Include `events` and `text_window` in `get_status()`.

### Phase 3: Verification & Documentation
1. Update `soar_bridge/test_client.py` to test visible event perception, text window perception, and output command lifecycle.
2. Update `product-management/soar_io_link_specification.md`, `Readme.md`, and `memory.md`.

