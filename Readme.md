# SoarRPG: RPG Maker MZ & Soar Cognitive Architecture Integration

This project integrates an **RPG Maker MZ/MV** game engine with the **Soar Cognitive Architecture (v9.6.5)** using Python SML (`Python_sml_ClientInterface`).

---

## 1. Specifications & Architecture

### System Topology
- **Game Engine**: RPG Maker MZ (HTML5 / PixiJS / NW.js)
- **Cognitive Architecture**: Soar 9.6.5 located at `C:\Users\genef\Documents\SOAR`
- **Bridge Layer**: Python 3.13 WebSocket Server with SML C-API bindings
- **Communication Protocol**: Full-duplex JSON WebSockets (`ws://127.0.0.1:9009`)

```
+------------------------------------+          WebSocket JSON          +------------------------------------+
|           RPG Maker MZ             | <------------------------------> |         Python SML Bridge          |
|  (js/plugins/SoarLink.js)          |        ws://127.0.0.1:9009       |       (soar_bridge/server.py)      |
+------------------------------------+                                  +-----------------+------------------+
                                                                                          |
                                                                                Python SML C-API
                                                                                          v
                                                                        +------------------------------------+
                                                                        |        Soar Kernel & Agent         |
                                                                        |   (soar_agents/grid_monitor.soar)  |
                                                                        +-----------------+------------------+
                                                                                          |
                                                                                    smlEVENT_PRINT
                                                                                          v
                                                                        +------------------------------------+
                                                                        |       Terminal Console Output      |
                                                                        +------------------------------------+
```

### Communication Protocol
- **Transport**: WebSocket on `127.0.0.1:9009`
- **Envelope Format**:
  ```json
  {
    "type": "string",
    "timestamp": 1729860000000,
    "payload": {}
  }
  ```
- **Control & Data Envelopes**:
  - `handshake` / `handshake_ack`: Handshake establishing client session and verifying Soar kernel initialization.
  - `grid_update` / `grid_ack`: Transmission of 5x5 perception grid (radius 2), visible interactive events, and active text window state around the active character (`$gamePlayer`).
  - `agent_command`: Dispatched by the Python bridge to RPG Maker when Soar generates output commands on `io.output-link` (`move`, `move-to`, `locate`, `interact`, `advance-text`).
  - `ping` / `pong`: Liveness check and latency telemetry.
  - `status_query` / `status_response`: Engine/bridge diagnostic query.

---

## 2. Perception Grid, Interactive Events, Text Window & Output Commands

- **Perception Grid**: 5x5 grid (radius 2, 25 cells total) centered on the active character (`$gamePlayer`).
- **Tile Information**: `passable` or `impassable` (derived from map bounds, tileset passage flags, and solid event collisions).
- **Working Memory Element (WME) Topology (Eaters Style)**:
  - Root: `io.input-link.my-location` (points to center cell `(0, 0)`).
  - Attributes: `^x <x> ^y <y>` on `my-location` and all 25 grid cells, `^step-id <step>` and `^is-moving <"true" | "false">` on `input-link`.
  - Directional attributes: each of the 25 cells connects to adjacent neighbors via `^north`, `^south`, `^east`, and `^west`. Outer perimeter edges ($|dx|=2$ or $|dy|=2$) link to a shared `boundary` cell with `^content impassable`.
- **Visible Interactive Events (`io.input-link`)**:
  - `^interactive-events-present <"true" | "false">` indicates whether any interactive event is within the 5x5 perception grid.
  - Each visible interactive event is attached directly to `io.input-link` as `^event <ev>` with attributes:
    - `^id <int>` (RPG Maker event ID)
    - `^name <string>` (Event name, e.g., `"GOAL A"`)
    - `^note <string>` (Event note field, e.g., `"TREASURE"`, if non-empty)
    - `^x <int>` and `^y <int>` (Map coordinates)
    - `^dx <int>` and `^dy <int>` (Relative offset from player)
- **Text Window Perception (`io.input-link.text-window`)**:
  - `^text-window <tw>` is always present on `io.input-link` with:
    - `^status <"open" | "closed">`
    - `^speaker <string>` (Speaker name or `"none"` when closed/unnamed)
    - `^text <string>` (Displayed dialogue text or `"none"` when closed)
  - Automatically updates and triggers a perception cycle in Soar whenever a text window opens, changes page, or closes.
- **Impasse Prevention**: Default wait operator (`top-state*propose*wait` and `top-state*apply*wait*random`) prevents state no-change impasses when stepping the cognitive cycle.
- **Output-Link Commands (Soar -> RPG Maker)**:
  - **Directional Move**: `(<ol> ^move <m>) (<m> ^direction left|right|up|down)`. Executed in RPG Maker via `$gamePlayer.moveStraight(d)`.
  - **Pathfinding Navigation**: `(<ol> ^move-to <mt>) (<mt> ^x <x> ^y <y>)`. Executed in RPG Maker via `$gameTemp.setDestination(x, y)` using built-in A* pathfinding (identical to clicking the destination tile in the user interface). Perceptual grid updates are transmitted to Soar at each step of the journey.
  - **Instant Relocation**: `(<ol> ^locate <l>) (<l> ^x <x> ^y <y>)` / `^teleport`. Executed in RPG Maker via `$gamePlayer.locate(x, y)`.
  - **Interact with Event**: `(<ol> ^interact <int>)` (optional `^x <x> ^y <y>`). Triggers interactive events on/facing the player or at adjacent coordinates `(x, y)`.
  - **Advance / Dismiss Text Window**: `(<ol> ^advance-text <at>)` / `^dismiss-text`. Advances or closes the active `Window_Message` dialogue box.
  - **Narrate Event Segment (Bridge -> LLM)**: `(<ol> ^narrate <n>) (<n> ^goal <g> ^start <s> ^end <e>)`. Serializes the WMEs in `^narrate` (e.g. `(N1 ^end 329 ^goal achieve-find-chest ^start 6)`) and passes them to `SoarNarrateLLM.produce_next_segment()`.
  - **Finalize Narrative (Bridge -> Logfile)**: `(<ol> ^close-narration <cn>)`. Runs `SoarNarrateLLM.build_narrative()` and writes the full narrative to `logs/narrative/narrative_<TIMESTAMP>.txt`.
  - **Command Lifecycle**: Bridge marks processed commands with `^status complete`, and Soar retracts them on the subsequent cycle.

---

## 3. Directory Structure

```text
SoarRPG/
├── .agents/
│   └── skills/
│       └── project-management/
│           └── SKILL.md              # Project memory & documentation governance skill
├── .gitignore                        # Git exclusion rules (Python, RPG Maker saves, Office locks, OS)
├── GEMINI.md                         # Project rules and agent behavioral guidelines
├── memory.md                         # Summary of all conversation requests and progress
├── Readme.md                         # Project specifications and technical documentation
├── product-management/
│   ├── soar_rpgmaker_link_implementation_plan.md     # Core implementation plan
│   ├── event_and_text_window_implementation_plan.md  # Event & text window bridge plan
│   └── soar_io_link_specification.md                 # Full I/O link technical reference
├── js/
│   ├── plugins/
│   │   └── SoarLink.js               # RPG Maker client plugin for Soar bridge, grid, events, & text
│   └── plugins.js                    # Plugin registry
├── soar_agents/
│   ├── grid_monitor.soar             # Soar elaboration rule printing grid, events, & text perception
│   └── agent_level1.soar             # Autonomous exploration & goal agent rules
└── soar_bridge/                      # Python SML bridge server
    ├── config.py                     # Bridge configuration (paths, host, port, rules)
    ├── sml_manager.py                # Soar SML kernel, agent, 5x5 grid, event & text WMEs
    ├── server.py                     # WebSocket server & envelope routing
    ├── run_bridge.bat                # Windows launcher batch script
    └── test_client.py                # Standalone test client for pipe verification
```

---

## 4. How to Run & Test (RPG Maker -> Soar -> Terminal)

### Step 1: Start the Soar Bridge Server
Run the bridge launcher script from the project root:
```powershell
.\soar_bridge\run_bridge.bat
```
Or directly using Python:
```powershell
# Default agent file (soar_agents/grid_monitor.soar):
python soar_bridge\server.py

# Specify a custom Soar agent file:
python soar_bridge\server.py -f agent_level1.soar
python soar_bridge\server.py --soar-file soar_agents/custom_agent.soar
python soar_bridge\server.py custom_agent.soar

# Launch with SoarJavaDebugger attached automatically:
python soar_bridge\server.py soar_narrate.soar --debugger

# Launch with SoarJavaDebugger AND manual stepping (step cycle-by-cycle in debugger):
python soar_bridge\server.py soar_narrate.soar --debugger --manual-step
```

For complete architectural details, see the [I/O Link Specification (Markdown)](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/soar_io_link_specification.md).

### Step 2: Run RPG Maker (or Test Client)
- **In RPG Maker**: Launch playtest. When the game boots, `SoarLink.js` connects automatically. Every time the player walks, an event appears/disappears, or a text window opens/closes, a `grid_update` is sent.
- **In Test Client**: Run `python soar_bridge\test_client.py` to simulate perception updates with visible events and text window state.

### Step 3: Observe Terminal Output
The bridge terminal displays incoming perception acknowledgments, visible events, open dialogue windows, and outgoing Soar commands:
```text
>>> [SOAR AGENT] Perception Data Acknowledged! Step #1 at Position [3, 2] <<<
>>> [SOAR AGENT] Visible Interactive Event: "GOAL A" at [2, 2] <<<
>>> [SOAR AGENT] Text Window OPEN! Speaker: "WATCHER" -- Text: "VICTORY" <<<
```

---

## 5. Current Phase & Future Roadmap

- [x] **Phase 1: Pipe Setup**: Dedicated bi-directional WebSocket bridge between RPG Maker and Soar SML.
- [x] **Phase 2: Perception Grid (Radius 2 / 5x5 Grid)**: Eaters-style interconnected grid graph under `input-link.my-location` with passable/impassable tile data and global `(x, y)` coordinates on all 25 cells.
- [x] **Phase 2.5: Elaboration Terminal Monitor**: Soar elaboration rules acknowledging perception data, events, and dialogue with wait operators preventing impasses.
- [x] **Phase 3: Output Link & Action Parser**: Soar command output parsing (`move`, `move-to`, `locate`, `interact`, `advance-text`), WebSocket dispatch, and RPG Maker execution.
- [x] **Phase 3.5: Interactive Event, Text Window & Movement Perception**: Full input-link awareness of visible interactive events (`^event`), NPC dialogue (`^text-window`), and movement state (`^is-moving`).
- [x] **Phase 3.8: Timestamped Input/Output & [IMPORTANT] Event Transition Logging**: Logs all input perceptions and output actions with millisecond timestamps to console and a per-run timestamped log file in `logs/bridge_logs/bridge_<TIMESTAMP>.log`, tagging entries with `[IMPORTANT]` when an event is seen for the first time or when the agent loses sight of a previously visible event.
- [x] **Phase 3.9: Episodic Memory (EpMem) Activation**: Automatically enables and initializes Soar's in-memory Episodic Memory (`epmem --enable`, `epmem --set database memory`, `epmem --init`) on agent creation.
- [x] **Phase 4: Cognitive Agent Narrative Generation (`SoarNarrateLLM`)**: Integrates `soar_narrate_llm.py` with the bridge (`^narrate` and `^close-narration` output-link commands), outputting completed narratives to `logs/narrative/narrative_<TIMESTAMP>.txt`.
