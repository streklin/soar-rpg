# Soar Cognitive Architecture: Input-Link & Output-Link Technical Specification

**Document Version**: 1.2.0  
**Project**: SoarRPG (RPG Maker MZ / Soar 9.6.5 Integration)  
**Location**: `product-management/soar_io_link_specification.md`  
**Word Export**: `product-management/Soar_IO_Link_Specification_Updated.docx`  

---

## 1. System Overview & Cognitive Loop

The SoarRPG bridge connects the **RPG Maker MZ** game engine to the **Soar Cognitive Architecture (v9.6.5)** using Python SML (`Python_sml_ClientInterface`) over a local WebSocket pipe (`ws://127.0.0.1:9009`).

In every cycle of interaction:
1. **Perception**: RPG Maker extracts:
   - The player's active position and a 5x5 tile perception window (radius 2), evaluated for passability.
   - All visible interactive events within the 5x5 perception grid (names, coordinates, notes, relative offsets).
   - The active message/text window state (open/closed, speaker name, displayed text).
2. **Input Phase**: The Python SML bridge updates Working Memory Elements (WMEs) under `io.input-link` and increments `^step-id`.
3. **Elaboration & Proposal**: Soar elaboration rules fire, and operators are proposed based on the perceived grid, events, and dialogue state.
4. **Decision Phase**: An operator is selected (e.g., directional move, pathfinding `move-to`, event interaction, text window dismissal, or wait).
5. **Application & Output Phase**: The selected operator places commands onto `io.output-link`.
6. **Action Execution**: Python SML parses the output commands, marks them with `^status complete`, and dispatches them via WebSocket to RPG Maker, where `$gamePlayer` / `Window_Message` executes the action.
7. **Cleanup**: On the subsequent cycle, Soar rules retract the completed command from `io.output-link`.

```
+------------------------------------+          WebSocket JSON          +------------------------------------+
|           RPG Maker MZ             | <------------------------------> |         Python SML Bridge          |
|  - $gamePlayer Movement            |      Perception Grid Updates     |  - WME Graph Builder               |
|  - Passability Scanner (Radius 2)  |      Interactive Events List     |  - Event & Text Window WME Sync    |
|  - Visible Interactive Event Scan  |      Text Window State           |  - Output Command Parser           |
|  - Window_Message Text Monitor     |      Agent Action Commands       |  - SML Event Print Callbacks       |
|  - Action Queue & Dispatcher       |                                  |                                    |
+------------------------------------+                                  +-----------------+------------------+
                                                                                          |
                                                                                Python SML C-API
                                                                                          v
                                                                        +------------------------------------+
                                                                        |        Soar Kernel & Agent         |
                                                                        |  - io.input-link  (Grid, Events,   |
                                                                        |                    Text Window)    |
                                                                        |  - io.output-link (Action Commands)|
                                                                        +------------------------------------+
```

---

## 2. Input-Link Specification (`io.input-link`)

The `io.input-link` provides the cognitive agent with real-time awareness of its environment:
1. **Eaters-style interconnected topological grid** with an expansion radius of 2 (a 5x5 grid of 25 cells).
2. **Visible interactive events** (`^interactive-events-present` and `^event` WMEs).
3. **Text window (NPC / Event dialogue)** (`^text-window` WME).

### 2.1 Root Structure

```text
(state <s> ^io.input-link <il>)
(<il> ^step-id <int>
      ^is-moving <"true" | "false">
      ^my-location <c00>
      ^cell_<dx>_<dy> <cell>
      ^boundary <bnd>
      ^interactive-events-present <"true" | "false">
      ^event <ev>
      ^text-window <tw>)
```

### 2.2 Global Attributes on `input-link`

| Attribute | Type | Description |
| :--- | :--- | :--- |
| `^step-id` | `Integer` | Monotonically increasing step counter. Incremented on every incoming perception update from RPG Maker (movement step, event change, or dialogue change). |
| `^is-moving` | `String` | `"true"` while the character is actively stepping or pathfinding toward a `move-to` destination (`$gamePlayer.isMoving() \|\| $gameTemp.isDestinationValid()`); `"false"` once the character has stopped. |
| `^my-location` | `Identifier` | Points to the center cell `(0, 0)` representing the current position of the player character (`$gamePlayer`). |
| `^boundary` | `Identifier` | Shared boundary sentinel representing impassable terrain outside the 5x5 perception window. |
| `^cell_<dx>_<dy>` | `Identifier` | References to each off-center cell where $dx, dy \in \{-2, -1, 0, 1, 2\}$ and $(dx, dy) \neq (0, 0)$. |
| `^interactive-events-present` | `String` | `"true"` if one or more interactive events are visible within the 5x5 perception window; `"false"` otherwise. |
| `^event` | `Identifier` | Zero or more WME identifiers (one per visible interactive event within the 5x5 perception grid). |
| `^text-window` | `Identifier` | Persistent WME structure representing the state and content of RPG Maker's message window (`Window_Message`). |

---

### 2.3 The Center Cell (`^my-location`)

The `^my-location` identifier represents the agent's current tile $(dx=0, dy=0)$:

```text
(<il> ^my-location <c00>)
(<c00> ^x <int>
       ^y <int>
       ^content <"passable" | "impassable">
       ^north <c0_m1>
       ^south <c0_p1>
       ^east  <cp1_0>
       ^west  <cm1_0>)
```

| Attribute | Type | Description |
| :--- | :--- | :--- |
| `^x` | `Integer` | Current global map X coordinate of the player character. |
| `^y` | `Integer` | Current global map Y coordinate of the player character. |
| `^content` | `String` | Passability status of the center tile (`"passable"` or `"impassable"`). |
| `^north` | `Identifier` | Pointer to the adjacent cell to the North: $(0, -1)$. |
| `^south` | `Identifier` | Pointer to the adjacent cell to the South: $(0, +1)$. |
| `^east` | `Identifier` | Pointer to the adjacent cell to the East: $(+1, 0)$. |
| `^west` | `Identifier` | Pointer to the adjacent cell to the West: $(-1, 0)$. |

---

### 2.4 The Perception Grid Topology (Radius 2 / 5x5 Grid)

The perception window spans relative offsets $dx \in \{-2, -1, 0, 1, 2\}$ and $dy \in \{-2, -1, 0, 1, 2\}$, producing **25 interconnected cells**.

#### 2.4.1 Cell Attributes

Every cell in the 5x5 field possesses the following working memory structure:

```text
(<cell> ^x <int>
        ^y <int>
        ^content <"passable" | "impassable">
        ^north <neighbor_cell | boundary>
        ^south <neighbor_cell | boundary>
        ^east  <neighbor_cell | boundary>
        ^west  <neighbor_cell | boundary>)
```

1. **`^x` and `^y`**:
   - Global map coordinates of that cell (`center_x + dx`, `center_y + dy`), automatically updated on every perception step.

2. **`^content`**:
   - `"passable"`: The tile allows movement. Evaluated in RPG Maker by verifying that:
     1. The tile is within map boundaries (`$gameMap.isValid(x, y)`).
     2. Tileset collision flags permit entry (`$gameMap.isPassable(x, y, d)` for at least one direction).
     3. No blocking NPC, event, or solid entity is occupying the tile (`$gameMap.eventsXyNt(x, y)`).
   - `"impassable"`: The tile is blocked (water, wall, obstacle, cliff, or solid NPC).

2. **Topological Connections (`^north`, `^south`, `^east`, `^west`)**:
   - Every cell is bidirectionally linked to its immediate neighbors:
     - `^north`: Cell at $(dx, dy - 1)$.
     - `^south`: Cell at $(dx, dy + 1)$.
     - `^east`: Cell at $(dx + 1, dy)$.
     - `^west`: Cell at $(dx - 1, dy)$.
   - If a neighbor lies outside the perception radius ($|dx| > 2$ or $|dy| > 2$), the pointer references the shared `^boundary` cell.

---

### 2.5 The Boundary Element (`^boundary`)

To prevent missing attribute impasses at the outer edge of perception, perimeter cells link to a dedicated `boundary` identifier:

```text
(<il> ^boundary <bnd>)
(<bnd> ^content impassable)
```

---

### 2.6 Visible Interactive Events (`^interactive-events-present` & `^event`)

Whenever an interactive event lies within the 5x5 perception grid ($dx, dy \in \{-2, -1, 0, 1, 2\}$), `^interactive-events-present` is set to `"true"` and an `^event <ev>` structure is attached directly under `io.input-link`:

```text
(<il> ^interactive-events-present <"true" | "false">
      ^event <ev>)
(<ev> ^id <int>
      ^name <string>
      ^note <string>
      ^x <int>
      ^y <int>
      ^dx <int>
      ^dy <int>)
```

| Attribute | Type | Description |
| :--- | :--- | :--- |
| `^id` | `Integer` | Unique RPG Maker map event ID (`event.eventId()`). |
| `^name` | `String` | Name of the event configured in the RPG Maker editor (`event.event().name`, e.g., `"GOAL A"`). |
| `^note` | `String` | Note field of the event (`event.event().note`, e.g., `"TREASURE"`). Present when non-empty. |
| `^x` | `Integer` | Global map X coordinate of the event. |
| `^y` | `Integer` | Global map Y coordinate of the event. |
| `^dx` | `Integer` | Relative X offset from the player ($dx = x_{\text{event}} - x_{\text{player}}$). |
| `^dy` | `Integer` | Relative Y offset from the player ($dy = y_{\text{event}} - y_{\text{player}}$). |

**Interactivity Filter**:
An event is included only if:
1. It is within the 5x5 perception window centered on `$gamePlayer`.
2. It is not erased (`!event._erased`) and has an active page (`event._pageIndex >= 0`).
3. Its trigger type is interactive (`0` = Action Button, `1` = Player Touch, `2` = Event Touch).
4. Its command list contains executable instructions (`event.list().length > 1`).

---

### 2.7 Text Window Perception (`^text-window`)

The `^text-window` structure on `io.input-link` tracks RPG Maker's message display window (`Window_Message` / `$gameMessage`) in real time:

```text
(<il> ^text-window <tw>)
(<tw> ^status <"open" | "closed">
      ^speaker <string>
      ^text <string>)
```

| Attribute | Type | Value When Closed | Value When Open | Description |
| :--- | :--- | :--- | :--- | :--- |
| `^status` | `String` | `"closed"` | `"open"` | Indicates whether a message/dialogue box is currently displayed on screen. |
| `^speaker` | `String` | `"none"` | Speaker name or `"none"` | The speaker name shown in `Window_NameBox` (`$gameMessage.speakerName()`, e.g., `"WATCHER"`). |
| `^text` | `String` | `"none"` | Displayed message text | The text content being displayed in the message window (`$gameMessage.allText()`, e.g., `"VICTORY"`). |

---

### 2.8 Perception Grid Matrix & Offsets Map

```text
               North (Row -2)
  (-2, -2) | (-1, -2) | ( 0, -2) | ( 1, -2) | ( 2, -2)
  ---------+----------+----------+----------+---------
  (-2, -1) | (-1, -1) | ( 0, -1) | ( 1, -1) | ( 2, -1)
West  -----+----------+----------+----------+-----  East
  (-2,  0) | (-1,  0) | ( 0,  0) | ( 1,  0) | ( 2,  0)  <-- ^my-location ($gamePlayer)
  ---------+----------+----------+----------+---------
  (-2,  1) | (-1,  1) | ( 0,  1) | ( 1,  1) | ( 2,  1)
  ---------+----------+----------+----------+---------
  (-2,  2) | (-1,  2) | ( 0,  2) | ( 1,  2) | ( 2,  2)
               South (Row +2)
```

---

## 3. Output-Link Specification (`io.output-link`)

The `io.output-link` is the command channel through which the Soar agent directs the RPG Maker environment to take actions.

### 3.1 Supported Output Commands

#### Command 1: Directional Move (`^move`)
Instructs the character to step one tile in a cardinal direction.

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^move <m>)
(<m> ^direction <direction_string>)
```

| Parameter | Type | Valid Values | Description |
| :--- | :--- | :--- | :--- |
| `^direction` | `String` | `"left"` / `"west"` / `4`<br>`"right"` / `"east"` / `6`<br>`"up"` / `"north"` / `8`<br>`"down"` / `"south"` / `2` | Cardinal direction for the step. |

**RPG Maker Execution**:
- Maps direction to numeric direction code ($2, 4, 6, 8$).
- Calls `$gamePlayer.moveStraight(d)`.

---

#### Command 2: Pathfinding Move-To (`^move-to`)
Commands the character to walk to a target tile using RPG Maker MZ's built-in A* pathfinding, identical to the player clicking or tapping on that tile in the user interface.

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^move-to <mt>)
(<mt> ^x <integer>
      ^y <integer>)
```

| Parameter | Type | Valid Values | Description |
| :--- | :--- | :--- | :--- |
| `^x` | `Integer` | Valid map X coordinate | Target destination X position on the active map. |
| `^y` | `Integer` | Valid map Y coordinate | Target destination Y position on the active map. |

**RPG Maker Execution**:
- Calls `$gameTemp.setDestination(x, y)`.
- RPG Maker MZ's engine runs `Game_Player.prototype.findDirectionTo(x, y)` (built-in A* search algorithm) on each step.
- The player character animates and walks tile-by-tile toward the target tile, sending updated perception at each step.

---

#### Command 3: Instant Teleportation / Relocation (`^locate` / `^teleport`)
Bypasses pathfinding and instantly teleports the character to specific map coordinates.

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^locate <loc>)
(<loc> ^x <integer>
       ^y <integer>)
```

---

#### Command 4: Interact with Event (`^interact`)
Triggers interaction with an interactive event at the player's current position, in front of the player, or at target coordinates `(x, y)`.

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^interact <int>)
# Optional target coordinates:
(<int> ^x <integer>
       ^y <integer>)
```

**RPG Maker Execution**:
- If `^x` and `^y` are provided and adjacent to `$gamePlayer`, turns the player toward `(x, y)` and starts the event on that tile. If further away, initiates pathfinding via `$gameTemp.setDestination(x, y)`.
- Otherwise, triggers any interactive event on the current tile (`checkEventTriggerHere([0, 1, 2])`) or the tile directly in front of the player (`checkEventTriggerThere([0, 1, 2])`).

---

#### Command 5: Advance / Dismiss Text Window (`^advance-text` / `^dismiss-text`)
Advances or closes an open dialogue window (`Window_Message`) when an NPC or event is speaking.

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^advance-text <at>)
```

**RPG Maker Execution**:
- Clears wait/pause flags on `SceneManager._scene._messageWindow` and calls `terminateMessage()`, closing or advancing the active dialogue page and sending an updated perception state (`^status closed`) back to Soar.

---

#### Command 6: Narrate Event Segment (`^narrate`)
Sends an episodic memory event segment to [`SoarNarrateLLM.produce_next_segment(wme)`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/soar_narrate_llm.py) in the Python bridge to generate a natural-language sentence for that segment.

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^narrate <n>)
(<n> ^goal <goal-name>
     ^start <start-cycle>
     ^end <end-cycle>)
```

**Python Bridge Execution**:
- Serializes the WMEs under `^narrate` into canonical Soar WME syntax: `(<id> ^end <end> ^goal <goal> ^start <start>)`.
- Calls `SoarNarrateLLM.produce_next_segment(wme_string)`.
- Marks `^narrate` with `^status complete`.

---

#### Command 7: Finalize & Output Narrative (`^close-narration`)
Instructs the Python bridge to assemble all generated narrative segments via [`SoarNarrateLLM.build_narrative()`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/soar_narrate_llm.py) and write the completed narrative to `logs/narrative/narrative_<TIMESTAMP>.txt`.

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^close-narration <cn>)
```

**Python Bridge Execution**:
- Calls `SoarNarrateLLM.build_narrative()`.
- Writes the resulting text to `logs/narrative/narrative_YYYYMMDD_HHMMSS.txt`.
- Marks `^close-narration` with `^status complete`.

---

### 3.2 Output Command Lifecycle & Handshake

```
+-----------------------------------------------------------------------------------------+
|                                    1. PROPOSAL & APPLICATION                            |
| Soar rule detects condition and creates command on io.output-link                       |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                   2. EXTRACTION BY SML BRIDGE                           |
| Python SML inspects agent.GetNumberCommands(), parses command name and parameters       |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                   3. STATUS COMPLETE MARKING                            |
| Python SML calls cmd.AddStatusComplete(), adding (^status complete) to WME graph        |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                  4. WEBSOCKET DISPATCH TO RPG                           |
| Server sends { "type": "agent_command", "payload": { "command": "...", ... } }          |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                 5. RPG MAKER EXECUTION & QUEUE                          |
| Plugin receives command and executes action via $gamePlayer / Window_Message            |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                6. OUTPUT-LINK RETRACTION (SOAR)                         |
| On next decision cycle, cleanup rule matches (^status complete) and retracts command    |
+-----------------------------------------------------------------------------------------+
```

---

### 3.3 Reference Soar Productions

#### 1. Detect Visible Interactive Event & Navigate to It
```soar
sp {elaborate*monitor*visible-event
   (state <s> ^io.input-link <il>)
   (<il> ^step-id <step>
         ^interactive-events-present true
         ^event <ev>)
   (<ev> ^name <name> ^x <ex> ^y <ey>)
-->
   (write (crlf) |>>> [SOAR AGENT] Visible Interactive Event: "| <name> |" at [| <ex> |, | <ey> |] <<<| (crlf))
}

sp {top-state*propose*move-to-visible-event
   (state <s> ^io.input-link <il>
              ^io.output-link <ol>)
   (<il> ^interactive-events-present true
         ^event <ev>
         ^text-window.status closed)
   (<ev> ^name <name> ^x <ex> ^y <ey>)
-->
   (<s> ^operator <o> + >)
   (<o> ^name move-to-event
        ^event-name <name>
        ^x <ex>
        ^y <ey>)
}

sp {top-state*apply*move-to-visible-event
   (state <s> ^operator <o>
              ^io.output-link <ol>)
   (<o> ^name move-to-event
        ^x <ex>
        ^y <ey>)
-->
   (<ol> ^move-to <mt>)
   (<mt> ^x <ex> ^y <ey>)
}
```

#### 2. Detect Open Text Window & Advance / Dismiss Dialogue
```soar
sp {elaborate*monitor*text-window-open
   (state <s> ^io.input-link <il>)
   (<il> ^step-id <step>
         ^text-window <tw>)
   (<tw> ^status open
         ^speaker <speaker>
         ^text <text>)
-->
   (write (crlf) |>>> [SOAR AGENT] Text Window OPEN! Speaker: "| <speaker> |" -- Text: "| <text> |" <<<| (crlf))
}

sp {top-state*propose*advance-text
   (state <s> ^io.input-link.text-window.status open
              ^io.output-link <ol>)
-->
   (<s> ^operator <o> + >)
   (<o> ^name advance-text)
}

sp {top-state*apply*advance-text
   (state <s> ^operator.name advance-text
              ^io.output-link <ol>)
-->
   (<ol> ^advance-text <at>)
}
```

#### 3. Command Retraction / Output Cleanup
```soar
sp {top-state*apply*clean-completed-commands
   (state <s> ^operator <o>
              ^io.output-link <ol>)
   (<ol> ^<cmd-name> <cmd>)
   (<cmd> ^status complete)
-->
   (<ol> ^<cmd-name> <cmd> -)
}
```

---

## 4. Bridge Server CLI Parameters & SoarJavaDebugger Integration

```powershell
python soar_bridge\server.py [positional_file] [-f SOAR_FILE] [-d | --debugger] [-m | --manual-step] [--host HOST] [-p PORT]
```

| Flag | Description |
| :--- | :--- |
| `-f`, `--soar-file` | Path or filename of the `.soar` production file to load on startup. |
| `-d`, `--debugger` | Automatically spawns `SoarJavaDebugger.jar` connected to the active Soar SML kernel (`127.0.0.1:12121`) and sets `watch 1`. |
| `-m`, `--manual-step` | Disables automatic `RunSelf(1)` stepping on incoming grid updates so you can step through phases/cycles manually inside `SoarJavaDebugger`. Any output-link commands generated while stepping in the debugger are automatically polled and dispatched to RPG Maker. |

