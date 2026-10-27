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
  - `grid_update` / `grid_ack`: Transmission of 5x5 perception grid (radius 2) around the active character (`$gamePlayer`).
  - `agent_command`: Dispatched by the Python bridge to RPG Maker when Soar generates output commands on `io.output-link` (e.g. directional `move` or coordinate `move_to`).
  - `ping` / `pong`: Liveness check and latency telemetry.
  - `status_query` / `status_response`: Engine/bridge diagnostic query.

---

## 2. Perception Grid & Soar Output-Link Commands

- **Perception Grid**: 5x5 grid (radius 2, 25 cells total) centered on the active character (`$gamePlayer`).
- **Tile Information**: `passable` or `impassable` (derived from map bounds, tileset passage flags, and solid event collisions).
- **Working Memory Element (WME) Topology (Eaters Style)**:
  - Root: `io.input-link.my-location` (points to center cell `(0, 0)`).
  - Attributes: `^x <x> ^y <y>` on `my-location`, `^step-id <step>` on `input-link`.
  - Directional attributes: each of the 25 cells connects to adjacent neighbors via `^north`, `^south`, `^east`, and `^west`. Outer perimeter edges ($|dx|=2$ or $|dy|=2$) link to a shared `boundary` cell with `^content impassable`.
- **Impasse Prevention**: Default wait operator (`top-state*propose*wait` and `top-state*apply*wait*random`) prevents state no-change impasses when stepping the cognitive cycle.
- **Output-Link Commands (Soar -> RPG Maker)**:
  - **Directional Move**: `(<ol> ^move <m>) (<m> ^direction left|right|up|down)`. Executed in RPG Maker via `$gamePlayer.moveStraight(d)`.
  - **Pathfinding Navigation**: `(<ol> ^move-to <mt>) (<mt> ^x <x> ^y <y>)`. Executed in RPG Maker via `$gameTemp.setDestination(x, y)` using built-in A* pathfinding (identical to clicking the destination tile in the user interface). Perceptual grid updates are transmitted to Soar at each step of the journey.
  - **Instant Relocation**: `(<ol> ^locate <l>) (<l> ^x <x> ^y <y>)` / `^teleport`. Executed in RPG Maker via `$gamePlayer.locate(x, y)`.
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
│   └── soar_rpgmaker_link_implementation_plan.md  # Core implementation plans
├── js/
│   ├── plugins/
│   │   └── SoarLink.js               # RPG Maker client plugin for Soar bridge & grid
│   └── plugins.js                    # Plugin registry
├── soar_agents/
│   └── grid_monitor.soar             # Soar elaboration rule printing grid perception
└── soar_bridge/                      # Python SML bridge server
    ├── config.py                     # Bridge configuration (paths, host, port, rules)
    ├── sml_manager.py                # Soar SML kernel, agent, & 3x3 grid graph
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
python soar_bridge\server.py -f my_agent.soar
python soar_bridge\server.py --soar-file soar_agents/custom_agent.soar
python soar_bridge\server.py custom_agent.soar
```
The terminal will display:
```text
[SoarSMLManager] Soar SML initialized successfully. Agent 'SoarRPGAgent' and 5x5 grid (radius 2) ready.
[SoarSMLManager] Loading Soar productions from: .../soar_agents/grid_monitor.soar
[SoarBridgeServer] === Soar Bridge Pipe Listening on ws://127.0.0.1:9009 ===
```

For complete architectural details, see the [I/O Link Specification (Markdown)](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/soar_io_link_specification.md) or [I/O Link Specification (Word .docx)](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/Soar_IO_Link_Specification.docx).

### Step 2: Run RPG Maker (or Test Client)
- **In RPG Maker**: Launch playtest. When the game boots, `SoarLink.js` connects automatically. Every time the player walks or teleports on the map, a `grid_update` is sent.
- **In Test Client**: Run `python soar_bridge\test_client.py` to simulate character movement steps.

### Step 3: Observe Terminal Output
The bridge terminal displays both the incoming perception acknowledgment and outgoing Soar commands:
```text
>>> [SOAR AGENT] Perception Data Acknowledged! Step #1 at Position [12, 8] <<<

========================================================================================
[SOAR AGENT] Output Command Generated: (move ^direction left) -> Sending to RPG Maker! 
========================================================================================
[SoarSMLManager] Retrieved Soar output command: {'command': 'move', 'direction': 'left'}
[SoarBridgeServer] Dispatching Soar output command to client: {'command': 'move', 'direction': 'left'}
```

---

## 5. Current Phase & Future Roadmap

- [x] **Phase 1: Pipe Setup**: Dedicated bi-directional WebSocket bridge between RPG Maker and Soar SML.
- [x] **Phase 2: Perception Grid (Radius 2 / 5x5 Grid)**: Eaters-style interconnected grid graph under `input-link.my-location` with passable/impassable tile data.
- [x] **Phase 2.5: Elaboration Terminal Monitor**: Soar elaboration rule acknowledging perception data with wait operators preventing impasses.
- [x] **Phase 3: Output Link & Action Parser**: Soar command output parsing (`move`, `move_to`/`locate`), WebSocket dispatch, and RPG Maker `$gamePlayer` execution.
- [ ] **Phase 4: Cognitive Agent Behavior**: Authoring higher-level Soar production rules (`.soar`) for autonomous navigation and decision-making.
# soar-rpg
