# SoarRPG: RPG Maker MZ & Soar Cognitive Architecture Integration

This project integrates an **RPG Maker MZ/MV** game engine with the **Soar Cognitive Architecture (v9.6.5)** using Python SML (`Python_sml_ClientInterface`).

---

## 1. Specifications & Architecture

### System Topology
- **Game Engine**: RPG Maker MZ (HTML5 / PixiJS / NW.js)
- **Cognitive Architecture**: Soar 9.6.5 located at `C:\Users\genef\Documents\SOAR`
- **Bridge Layer**: Python 3.13 WebSocket Server with SML C-API bindings
- **Communication Protocol**: Full-duplex JSON WebSockets (`ws://127.0.0.1:9009`)

- **Narration**: Claude Sonnet (`claude-sonnet-4-6`) via LangChain (`soar_narrate_llm.py`, `log_narrate_llm.py`), API key read from `.env`. `SoarNarrateLLM` caches its system prompt (Anthropic prompt caching), so every segment call after the first reads it from the cache; `LogNarrateLLM` makes one call per run and isn't cached; a local `qwen3:4b` (Ollama) setup is kept commented out

```
+------------------------------------+          WebSocket JSON          +------------------------------------+
|           RPG Maker MZ             | <------------------------------> |         Python SML Bridge          |
|  (js/plugins/SoarLink.js)          |        ws://127.0.0.1:9009       |       (soar_bridge/server.py)      |
+------------------------------------+                                  +--------+-----------------+---------+
                                                                                 |                 |
                                                                         Python SML C-API     ^narrate /
                                                                                 v            ^close-narration
                                                                +----------------------------+     |
                                                                |    Soar Kernel & Agent     |     v
                                                                |  (soar_agents/*.soar,      |  +------------------------------+
                                                                |   EpMem enabled)           |  |  SoarNarrateLLM (segments)   |
                                                                +-------------+--------------+  |  LogNarrateLLM  (bridge log) |
                                                                              |                 +--------------+---------------+
                                                                        smlEVENT_PRINT                         |
                                                                              v                                v
                                                                +----------------------------+  +------------------------------+
                                                                |  Terminal + bridge log     |  |  logs/narrative/*.txt        |
                                                                |  logs/bridge_logs/*.log    |  |                              |
                                                                +----------------------------+  +------------------------------+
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
  - `grid_update` / `grid_ack`: Transmission of 5x5 perception grid (radius 2), visible interactive events, and active text window state around the active character (`$gamePlayer`). Sent whenever the player moves, an event appears/disappears, a cell's reachability changes (e.g. a door opens), or a text window opens/closes. The `grid_ack` returns the normalized cell contents (`cells`), event transitions (with each event's parsed `class` and `short_name`), and any output-link commands.
  - `agent_command`: Dispatched by the Python bridge to RPG Maker when Soar generates output commands on `io.output-link` (`move`, `move-to`, `locate`, `interact`, `advance-text`).
  - `ping` / `pong`: Liveness check and latency telemetry.
  - `status_query` / `status_response`: Engine/bridge diagnostic query.

---

## 2. Perception Grid, Interactive Events, Text Window & Output Commands

- **Perception Grid**: 5x5 grid (radius 2, 25 cells total) centered on the active character (`$gamePlayer`).
- **Tile Information (`^content`)**: one of
  - `passable` — walkable, and the player can currently reach it from where they stand.
  - `unreachable` — walkable, but cut off (behind a wall, past a closed door, etc.).
  - `impassable` — wall, off-map, or occupied by a blocking (normal-priority) event such as a chest or closed door.
- **Reachability**: `SoarLink.js` flood-fills the **whole map** from the player's tile each time the grid is built, using RPG Maker's own per-direction passability and event-collision checks (debug walk-through is ignored). The whole map is searched because a cell in the 5x5 window may only be reachable via a path that leaves the window. The result is cached until the player moves or any event's position, page, priority, through flag, or erased state changes, so cells behind a door become `passable` as soon as the door opens. Agents should only treat `^content passable` cells as movement targets.
- **Working Memory Element (WME) Topology (Eaters Style)**:
  - Root: `io.input-link.my-location` (points to center cell `(0, 0)`).
  - Attributes: `^x <x> ^y <y>` on `my-location` and all 25 grid cells, `^step-id <step>` and `^is-moving <"true" | "false">` on `input-link`.
  - Directional attributes: each of the 25 cells connects to adjacent neighbors via `^north`, `^south`, `^east`, and `^west`. Outer perimeter edges ($|dx|=2$ or $|dy|=2$) link to a shared `boundary` cell with `^content impassable`.
- **Event Naming Convention (RPG Maker editor)**: interactive events are named `<type> <id>`, where `<type>` is one of the object classes in `EVENT_CLASSES` (`soar_bridge/config.py`):

  | Class | Editor name | `^class` | `^name` |
  |---|---|---|---|
  | chest | `chest` or `chest A` (the agent's chest goal accepts any chest) | `chest` | `chest` / `A` |
  | door | `door Red` | `door` | `Red` |
  | switch | `switch Red` | `switch` | `Red` |
  | potion | `potion 1` | `potion` | `1` |
  | monster | `monster A` | `monster` | `A` |
  | anything else | e.g. `HEALING` | `unknown` | `HEALING` (full name) |

  The type is matched case-insensitively and lowercased; the id keeps its spelling. Classes that take no id (currently only `chest`) are listed in `UNNAMED_EVENT_CLASSES`. Names that don't parse get `^class unknown` and a one-time warning in the bridge log. Parsing lives in `soar_bridge/event_names.py`.
- **Expected event setup in RPG Maker** (the agent relies on these behaviours):
  - **chest / switch / potion / monster**: normal priority (blocks movement), triggered by touch, and erased after running, so the agent can step onto the tile afterwards. A switch turns on the self-switch/switch that opens its door. A potion uses *Recover All*. A monster does 25–50 damage (e.g. *Change HP* by a random variable) and leads to *Game Over* at 0 HP.
  - **door**: normal priority with no commands while closed; an erased/below-player page once its switch is on.
- **Health (`io.input-link ^health`)**: `(<h> ^hp <int> ^max-hp <int>)` for the party leader, sent by `SoarLink.js` with each `grid_update` (a change in HP triggers an update). Created on the first update that carries health.
- **Game Over (`io.input-link ^game-over <"true" | "false">`)**: `true` once RPG Maker reaches its Game Over scene (the chest's event runs Game Over; so does the party dying). `SoarLink.js` sends one last `grid_update` with `game_over: true` when the scene starts, since nothing else is sent after the map scene ends.
- **Visible Objects (`io.input-link ^seen`)** — the primary object representation for agent logic:
  - One `^seen <k>` per **currently visible** interactive event:
    `(<k> ^class chest ^name chest ^full-name chest ^id 1 ^x 5 ^y 2 ^dx 2 ^dy 0 ^reachable true)`
    - `^class`, `^name`, `^full-name` — parsed from the event name (see table above).
    - `^id <int>` — RPG Maker event ID (use with `^x`/`^y` to tell apart several chests in view).
    - `^x <int>` / `^y <int>` — absolute map coordinates (same frame as `my-location`).
    - `^dx <int>` / `^dy <int>` — offset from the player (changes as the player moves).
    - `^reachable <"true" | "false">` — whether the player can currently get to the object (its tile, or a neighbouring tile it can be walked into from, is reachable). `false` for e.g. a switch seen through a closed door. Updated in place while the object stays in view.
  - While an object stays in view, `<k>` keeps the **same identifier**; only its coordinates are updated. This prevents rules matching it from retracting and re-firing every step.
  - `<k>` is removed when the object leaves view. Agents that need to remember an object must **copy its values** into their own state (e.g. `^known-objects`) rather than keep a pointer to `<k>`.
- **Legacy Visible Events (`io.input-link ^event`)** — retained for older agents:
  - `^interactive-events-present <"true" | "false">` indicates whether any interactive event is within the 5x5 perception grid.
  - Each visible interactive event is attached as `^event <ev>` with `^id`, `^name` (full editor name), `^note` (if non-empty), `^x`, `^y`, `^dx`, `^dy`. These subtrees are rebuilt every step (new identifiers each time).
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
  - **Finalize Narrative (Bridge -> Logfile)**: `(<ol> ^close-narration <cn>)`. Runs `SoarNarrateLLM.build_narrative()` and writes the full narrative to `logs/narrative/narrative_<TIMESTAMP>.txt`. Once that file is saved, if `ENABLE_LOG_NARRATION` in `soar_bridge/config.py` is on (on by default; turn it off with qwen3:4b, which can't narrate a ~45k-token log usefully), the bridge runs `LogNarrateLLM.generate()` on the current run's bridge log and writes `logs/narrative/log_narrative_<TIMESTAMP>.txt` (same timestamp), giving a second narration built from the raw Soar ⇄ RPG Maker traffic. `[NARRATIVE]` log entries are filtered out first so the log narration is independent of the segment narration. A failure here is logged and does not affect the Soar narrative. Next the bridge writes a token usage report: `logs/narrative/token_usage_<TIMESTAMP>.json` (per-LLM totals plus every call's input/output tokens, prompt-cache reads/writes and time; with qwen3:4b, output tokens include its thinking) and one row per LLM appended to `logs/narrative/token_usage_summary.csv`. **The bridge then exits** (pass `--keep-running` / `-k` to keep it up).
  - **End of game**: from the `game_over` update (or the first `^narrate`) onwards, RPG Maker no longer drives the agent, so the bridge runs it itself (from its poll loop) until `^close-narration`, and ignores further perception updates. With `--manual-step` the debugger still drives it.
  - **Command Lifecycle**: Bridge marks processed commands with `^status complete`, and Soar retracts them on the subsequent cycle.

---

## 3. Soar Agents

| File | Purpose |
|---|---|
| `grid_monitor.soar` | Default agent. Elaboration rules that print grid, event, and text perception. |
| `agent_level1.soar` | Early autonomous exploration & goal agent. |
| `soar_narrate_v1.soar` – `v3.soar` | Narration agents: frontier exploration, chest goal, episodic-memory context segments, `^narrate` output. Use the legacy `^event` input. |
| `soar_narrate_v4.soar` | Current goal-driven agent built on `^seen` (see below). |

### `soar_narrate_v4.soar` design
- **Bookkeeping operators** (`init-context`, `mark-visited`, `update-map`, `set-current-goal`, `record-seen`) are proposed on the top state with `+ > =`, so they always interrupt goal operators and are indifferent to each other.
- **Goal operators** (`search-for-objective`, `achieve-objective`) are proposed with `+ =` and implemented in substates (operator no-change), e.g. `move-to-frontier` under `search-for-objective` and `complete-objective` under `achieve-objective`.
- **Goal**: `set-current-goal` (o-supported) creates `(<ts> ^current-goal <g>)` `(<g> ^objective search ^success false ^target <t>)` `(<t> ^class chest ^name chest)`.
- **Object memory**: `record-seen` copies each visible `^seen` object's `^class ^name ^x ^y ^reachable` into `(<ts> ^known-objects <k>)`, skipping objects already known or completed at that location. `update-reachable` refreshes `^reachable` whenever the object is seen again with a different value; out of view the last value is kept. Objects with `^reachable false` never satisfy a goal (and blocked monsters aren't fought), so the agent doesn't head for something it can see but can't get to.
- **Flow**: with no matching known object → `search-for-objective` explores the frontier (only `passable` cells). Frontier cells the grid later shows as `unreachable` or `impassable` are dropped (`prune-frontier`). Once a matching object is known → `achieve-objective` issues `move-to` its location. Touching it erases it; standing on its tile → `complete-objective` moves it to `^completed-objects` and removes `^current-goal`.
- **Goal stack**: interrupting goals keep the goal they replace in `^resume`; `complete-objective` restores it (otherwise `set-current-goal` sets a new chest goal). `^pending-goal` lists the whole chain so interrupts don't re-fire.
  - **Door → switch**: seeing `door <n>` → find and press `switch <n>`. Pressing it puts door `<n>`'s tile back on the frontier, so the agent returns to look through the opened door.
  - **Promote / drop**: goals are stacked in the order doors are seen, not the order they can be opened. When nothing reachable satisfies the current goal but a goal further down the stack has a known, reachable target, `promote-goal` puts it on top (e.g. press switch C now, even though switch B was asked for last). A goal whose target was already completed this way is skipped by `drop-completed-goal` when it comes back round.
  - **Low health → potion**: `^hp` < 50 → find any potion (`^name any`).
  - **Blocked → monster**: a monster is known, no frontier is left, the goal can't be reached, and `^hp` > 50 → fight it. If `^hp` ≤ 50 in that situation → potion first.
  - **Death**: `^hp` ≤ 0 → a `died` event is recorded.
- **End of game**: there is only one chest. Opening it runs Game Over in RPG Maker, so the chest is never erased; `^game-over true` while beside the chest being pursued (with `^hp` > 0) counts as opening it (`complete-objective`). Completing the chest sets `^game-finished true`, which stops a new chest goal being set and starts the narrative. Death (`^hp` ≤ 0) also sets `^game-finished`.
- **Narrative**: segments (goal + target, start/end episode, `^success`, `^hp-start`/`^hp-end`) and instant events (`discover-door`, `low-health`, `blocked-by-monster`, `objective-achieved` when the chest is opened, `died`) are narrated in chronological order once the game is finished, or on request when `^io.input-link.command explain` is added (from the debugger).

---

## 4. Directory Structure

```text
SoarRPG/
├── .agents/
│   └── skills/
│       └── project-management/
│           └── SKILL.md              # Project memory & documentation governance skill
├── .env.example                      # Template for .env (ANTHROPIC_API_KEY for narration)
├── .gitignore                        # Git exclusion rules (Python, RPG Maker saves, Office locks, OS)
├── GEMINI.md                         # Project rules and agent behavioral guidelines
├── memory.md                         # Summary of all conversation requests and progress
├── Readme.md                         # Project specifications and technical documentation
├── SoarNarrateSchema.drawio          # Narration / context-memory schema diagram
├── data/                             # RPG Maker maps & database (test maps Map001–Map011)
├── product-management/
│   ├── soar_rpgmaker_link_implementation_plan.md     # Core implementation plan
│   ├── event_and_text_window_implementation_plan.md  # Event & text window bridge plan
│   ├── soar_narrate_llm_integration_plan.md          # LLM narration integration plan
│   └── soar_io_link_specification.md                 # Full I/O link technical reference
├── js/
│   ├── plugins/
│   │   └── SoarLink.js               # RPG Maker client plugin: grid + reachability, events, text, command execution
│   └── plugins.js                    # Plugin registry
├── logs/
│   ├── bridge_logs/                  # bridge_<TIMESTAMP>.log, one per bridge run
│   └── narrative/                    # narrative_<TS>.txt (Soar segments) & log_narrative_<TS>.txt (log narration)
├── soar_agents/
│   ├── grid_monitor.soar             # Default: prints grid, events, & text perception
│   ├── agent_level1.soar             # Early exploration & goal agent
│   ├── soar_narrate_v1..v3.soar      # Narration agents (legacy ^event input)
│   └── soar_narrate_v4.soar          # Current goal-driven agent (^seen input)
└── soar_bridge/                      # Python SML bridge server
    ├── config.py                     # Paths, host/port, EVENT_CLASSES / UNNAMED_EVENT_CLASSES, log dirs
    ├── event_names.py                # "<type> <id>" event-name parser -> (class, name)
    ├── sml_manager.py                # Soar SML kernel, agent, 5x5 grid, ^seen / ^event & text WMEs
    ├── server.py                     # WebSocket server, envelope routing, narration triggers
    ├── soar_narrate_llm.py           # SoarNarrateLLM: narrates ^narrate segments
    ├── log_narrate_llm.py            # LogNarrateLLM: narrates a whole bridge log
    ├── run_bridge.bat                # Windows launcher batch script
    ├── test_client.py                # Standalone WebSocket test client for pipe verification
    └── test_event_names.py           # pytest unit tests for event-name parsing
```

---

## 5. How to Run & Test (RPG Maker -> Soar -> Terminal)

### Step 0: Setup
- Python 3.13 with `websockets`, `python-dotenv`, `langchain`, and `langchain-anthropic` (plus `pytest` for the unit tests).
- Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` (only needed for narration).
- Soar 9.6.5 at `C:\Users\genef\Documents\SOAR` (override with the `SOAR_HOME` environment variable).

### Step 1: Start the Soar Bridge Server
Run the bridge launcher script from the project root:
```powershell
.\soar_bridge\run_bridge.bat
```
Or directly using Python:
```powershell
# Default agent file (soar_agents/grid_monitor.soar):
python soar_bridge\server.py

# Current agent (file names are resolved against the working dir, project root, and soar_agents/; .soar is optional):
python soar_bridge\server.py soar_narrate_v4

# Equivalent flag forms:
python soar_bridge\server.py -f soar_narrate_v4.soar
python soar_bridge\server.py --soar-file soar_agents/soar_narrate_v4.soar

# Launch with SoarJavaDebugger attached automatically (-d):
python soar_bridge\server.py soar_narrate_v4 --debugger

# Launch with SoarJavaDebugger AND manual stepping (step cycle-by-cycle in debugger) (-m):
python soar_bridge\server.py soar_narrate_v4 --debugger --manual-step

# The bridge exits once the explanation is saved; to keep it running afterwards (-k):
python soar_bridge\server.py soar_narrate_v4 --keep-running

# Other options: --host, --port/-p (default 9009), --log-file/-l (default logs/bridge_logs/bridge_<TIMESTAMP>.log)
```

For complete architectural details, see the [I/O Link Specification](product-management/soar_io_link_specification.md).

### Step 2: Run RPG Maker (or Test Client)
- **In RPG Maker**: Launch playtest. When the game boots, `SoarLink.js` connects automatically (plugin parameter `AutoConnect`). A `grid_update` is sent whenever the player walks, an event appears/disappears, a cell's reachability changes, or a text window opens/closes.
- **In Test Client**: With the bridge running, run `python soar_bridge\test_client.py` to simulate a perception update (a `chest`, an `impassable` and an `unreachable` cell, an open text window) and check the acknowledgement.
- **Unit tests**: `python -m pytest soar_bridge` (event-name parsing; no Soar or bridge required).

> **Note:** `SoarLink.js` auto-connects to `ws://127.0.0.1:9009` when loaded. If you load it outside RPG Maker (e.g. in a Node test harness), stub `PluginManager.parameters()` to return `{ AutoConnect: "false" }` first; otherwise it defaults to `true` and will send test data to any running bridge.

### Step 3: Observe Terminal Output
The bridge terminal displays incoming perception acknowledgments, visible events, open dialogue windows, and outgoing Soar commands:
```text
>>> [SOAR AGENT] Perception Data Acknowledged! Step #1 at Position [3, 2] <<<
>>> [SOAR AGENT] Visible Interactive Event: "GOAL A" at [2, 2] <<<
>>> [SOAR AGENT] Text Window OPEN! Speaker: "WATCHER" -- Text: "VICTORY" <<<
```

---

## 6. Current Phase & Future Roadmap

- [x] **Phase 1: Pipe Setup**: Dedicated bi-directional WebSocket bridge between RPG Maker and Soar SML.
- [x] **Phase 2: Perception Grid (Radius 2 / 5x5 Grid)**: Eaters-style interconnected grid graph under `input-link.my-location` with tile data and global `(x, y)` coordinates on all 25 cells.
- [x] **Phase 2.5: Elaboration Terminal Monitor**: Soar elaboration rules acknowledging perception data, events, and dialogue with wait operators preventing impasses.
- [x] **Phase 3: Output Link & Action Parser**: Soar command output parsing (`move`, `move-to`, `locate`, `interact`, `advance-text`), WebSocket dispatch, and RPG Maker execution.
- [x] **Phase 3.5: Interactive Event, Text Window & Movement Perception**: Full input-link awareness of visible interactive events (`^event`), NPC dialogue (`^text-window`), and movement state (`^is-moving`).
- [x] **Phase 3.8: Timestamped Input/Output & [IMPORTANT] Event Transition Logging**: Logs all input perceptions and output actions with millisecond timestamps to console and a per-run timestamped log file in `logs/bridge_logs/bridge_<TIMESTAMP>.log`, tagging entries with `[IMPORTANT]` when an event is seen for the first time or when the agent loses sight of a previously visible event.
- [x] **Phase 3.9: Episodic Memory (EpMem) Activation**: Automatically enables and initializes Soar's in-memory Episodic Memory (`epmem --enable`, `epmem --set database memory`, `epmem --init`) on agent creation.
- [x] **Phase 4: Cognitive Agent Narrative Generation (`SoarNarrateLLM`)**: Integrates `soar_narrate_llm.py` with the bridge (`^narrate` and `^close-narration` output-link commands), outputting completed narratives to `logs/narrative/narrative_<TIMESTAMP>.txt`.
- [x] **Phase 4.5: Log Narration (`LogNarrateLLM`)**: After each final narrative is saved, the current bridge log is narrated and saved as `logs/narrative/log_narrative_<TIMESTAMP>.txt`.
- [x] **Phase 5: Typed World Objects (`^seen`)**: Event names parsed as `<type> <id>` into `^class` / `^name` / `^full-name` for chests, doors, switches, and potions (`unknown` otherwise), with stable identifiers while in view. Legacy `^event` retained.
- [x] **Phase 5.1: Reachability**: Grid cells reported as `passable` / `unreachable` / `impassable` using a whole-map flood fill from the player.
- [x] **Phase 5.2: Goal-Driven Agent (`soar_narrate_v4.soar`)**: Goal / known-objects / completed-objects memory with search → achieve → complete flow.
- [ ] **Next**: Rename map events to the `<type> <id>` convention; door & switch goals; combat special case; narration integration for v4.
