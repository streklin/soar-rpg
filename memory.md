# Project Memory: SoarRPG

This document maintains a persistent history of user requests, system decisions, and progress across all conversations.

---

## Conversation 1 (2026-10-25)

### User Requests
1. Connect the RPG Maker project to the Soar Cognitive Architecture using Python SML.
2. Soar is installed at: `C:\Users\genef\Documents\SOAR`.
3. Strict scope boundary: **Do not fill in input links or cognitive functionality**—only set up the communication pipe between the two systems.
4. Create an implementation plan and store all implementation plans in a folder called `product-management`.
5. Keep a `memory.md` file summarizing requests of all conversations.
6. Create a skill or equivalent so this management workflow persists across conversations.
7. Keep a `Readme.md` file to track project specifications as development moves forward.

### Key Decisions & Architecture
- **Communication Channel**: Local WebSocket server (`ws://127.0.0.1:9009`).
- **Python SML Bridge**: Located in `soar_bridge/`, initializes Soar Kernel and agent `SoarRPGAgent`.
- **RPG Maker Client**: Added plugin `js/plugins/SoarLink.js` and registered in `js/plugins.js`.
- **Governance Setup**: `GEMINI.md`, `.agents/skills/project-management/SKILL.md`, `Readme.md`, and `product-management/soar_rpgmaker_link_implementation_plan.md`.

---

## Conversation 2 (2026-10-25)

### User Requests
1. Send a **3x3 grid of tiles** centered around the current active character to Soar.
2. For now, represent **passable / impassable** data (future tile information will be added later).
3. Each cell must have a **north, south, east, and west** connection—modeled after how the **Eaters** environment represents its grid.

### Key Decisions & Architecture
- **RPG Maker Tile Extraction (`js/plugins/SoarLink.js`)**:
  - Center on `$gamePlayer.x`, `$gamePlayer.y`.
  - Span offsets $dx \in \{-1, 0, 1\}$, $dy \in \{-1, 0, 1\}$.
  - Automatically emits `grid_update` over WebSocket whenever the character steps (`increaseSteps`) or teleports (`locate`).
- **Soar Working Memory Graph (`soar_bridge/sml_manager.py`)**:
  - The center cell $(0, 0)$ is attached to `input-link` as `^my-location`.
  - 9 cell identifiers are instantiated and linked with `north`, `south`, `east`, and `west` connections using `agent.CreateSharedIdWME`.
  - Outer perimeter borders connect to a dedicated `boundary` cell with `^content impassable`.

---

## Conversation 3 (2026-10-26)

### User Requests
1. Create a basic Soar program that contains an **elaboration rule** printing out the input-link state each time it changes.
2. Set up and test the end-to-end loop: **RPGMaker -> Soar -> Output in the terminal**.

### Key Decisions & Architecture
- **Soar Elaboration Program (`soar_agents/grid_monitor.soar`)**:
  - Created elaboration rule `elaborate*monitor*perception-grid`.
  - Matches `io.input-link.my-location` and all 9 interconnected cells along with `^step-id` and coordinates `^x`, `^y`.
  - Uses Soar RHS `(write ...)` to format and output the 3x3 grid into the console.
- **Python SML Print Streaming & Execution Trigger**:
  - Registered `agent.RegisterForPrintEvent(sml.smlEVENT_PRINT, ...)` to stream Soar `write` actions directly to stdout/terminal in real time.
  - Set `watch 0` on the Soar agent to suppress internal trace noise and display clean perception output.
  - In `update_grid()`, increments `step_id` WME and calls `agent.RunSelf(1)` upon each incoming grid update from RPG Maker so Soar cycles immediately and fires the elaboration.
- **Verification**:
  - Ran `test_client.py` against `server.py` and confirmed Soar elaboration fires for each step, outputting the formatted perception grid to the terminal.

### Current Status
- End-to-end loop verified: RPG Maker movement -> WebSocket pipe -> Python SML -> Soar elaboration -> Live terminal display.
- **Plugin Loading Fix**: Resolved issue where RPG Maker editor rewrote `plugins.js` by adding `SoarLink.js` directly to `main.js`'s `scriptUrls`, ensuring it is always loaded. Added `Game_Player.update` and `Scene_Map.start` hooks.

---

## Conversation 4 (2026-10-26)

### User Requests
1. The radius of area an agent should be able to detect should be **two** (the previous system assumed a radius of one / 3x3 grid).

### Key Decisions & Architecture
- **Perception Radius Expansion ($R=2$, 5x5 Grid, 25 Cells)**:
  - **RPG Maker Plugin (`js/plugins/SoarLink.js`)**:
    - Expanded perception scanner to support configurable radius (default `radius = 2`).
    - Scans relative offsets $dx, dy \in \{-2, -1, 0, 1, 2\}$, generating 25 cell entries with coordinates and passability status.
    - Updated handshake payload and grid envelopes to report `radius: 2`.
  - **Python SML Bridge (`soar_bridge/sml_manager.py`)**:
    - Upgraded WME graph builder to generate a parameterized $(2R + 1) \times (2R + 1)$ grid of interconnected cells.
    - Centers at $(0, 0)$ (`^my-location`), establishing bidirectional `^north`, `^south`, `^east`, `^west` links between adjacent cells.
    - Connects outer perimeter edges (at $|dx|=2$ or $|dy|=2$) to shared `boundary` WMEs (`^content impassable`).
  - **Impasse Prevention & Operator Proposal (`soar_agents/grid_monitor.soar`)**:
    - Resolved state no-change impasse error (`Goal stack depth exceeded 23 on a no-change impasse`) by adding standard default `wait` operator proposals (`top-state*propose*wait` and `top-state*apply*wait*random`).
  - **Soar Elaboration Monitor (`soar_agents/grid_monitor.soar`)**:
    - Updated `elaborate*monitor*perception-grid*radius2` to match the 5x5 grid topology and print a 5-row ASCII grid representation to the console.
  - **Test Client (`soar_bridge/test_client.py`)**:
    - Updated test client to generate 25-cell (radius 2) simulated perception grids.

### Current Status
- Full end-to-end verification succeeded:
  - RPG Maker / Test Client -> WebSocket pipe -> Python SML bridge -> Soar Agent (`RunSelf(1)`) -> Terminal prints formatted 5x5 grid with no impasses.

---

## Conversation 5 (2026-10-26)

### User Requests
1. The 25-cell elaboration was brittle and not triggering reliably; requested to stop printing the full grid state and instead have the system acknowledge incoming data to verify the connection is working.

### Key Decisions & Architecture
- **Simplified Soar Acknowledgment Elaboration (`soar_agents/grid_monitor.soar`)**:
  - Replaced the large 25-cell topology matching rule with `elaborate*acknowledge*data-received`.
  - Directly matches `io.input-link.step-id` and active character location `^my-location (^x, ^y)`.
  - On each step update from RPG Maker or test client, immediately prints:
    `>>> [SOAR AGENT] Perception Data Acknowledged! Step #<step> at Position [<x>, <y>] <<<`
- **RPG Maker Movement Hook Hardening (`js/plugins/SoarLink.js`)**:
  - Added `Game_Player.prototype.increaseSteps` hook to guarantee grid updates fire on every single tile step taken by the player.

---

## Conversation 6 (2026-10-26)

### User Requests
1. Test the link in the other direction (Soar -> RPG Maker).
2. Support giving a new known position or a direction to an active agent.
3. For the test, have Soar send a directional command to the left to the `output-link` and RPG Maker handle it.

### Key Decisions & Architecture
- **Soar Output-Link Rule Generation (`soar_agents/grid_monitor.soar`)**:
  - Authored `top-state*propose*test-move-left` and `top-state*apply*test-move-left`. On first perception, the operator places `(<ol> ^move <m>)` with `(<m> ^direction left)` on `io.output-link`.
  - Added `top-state*apply*clean-completed-commands` to remove any completed command (`^status complete`) from `io.output-link`, allowing the agent to return cleanly to `wait`.
- **Python SML Bridge Output Parser (`soar_bridge/sml_manager.py`)**:
  - Added `get_pending_commands()`, parsing all commands from `agent.GetNumberCommands()`, extracting attributes (`direction`, `x`, `y`), and marking `cmd.AddStatusComplete()`.
  - Advanced execution stepping in `update_grid()` so the operator application cycle executes and outputs commands without delay.
- **WebSocket Dispatch (`soar_bridge/server.py`)**:
  - Dispatches parsed Soar commands as `"agent_command"` WebSocket envelopes to connected clients.
  - Added forwarding for external `"send_command"` messages to support interactive control.
- **RPG Maker Command Execution & Queue (`js/plugins/SoarLink.js`)**:
  - Added listener for `"agent_command"` envelopes.
  - Implemented queueing and dispatching in `Game_Player.prototype.update`:
    - Directional move (`left`/`right`/`up`/`down`): executes `$gamePlayer.moveStraight(d)` (with $d=4$ for left).
    - Position relocation (`move_to`/`locate`): executes `$gamePlayer.locate(x, y)`.
  - Added console helpers on `window.SoarLink`: `window.SoarLink.move(dir)` and `window.SoarLink.moveTo(x, y)`.
- **Test Client & Verification**:
  - Updated `soar_bridge/test_client.py` and confirmed end-to-end receipt of `agent_command: {'command': 'move', 'direction': 'left'}`.

---

## Conversation 7 (2026-10-26)

### User Requests
1. Create a document (preferably Word `.docx`, or Markdown) detailing all properties of the `input-link` and `output-link` created for Soar.
2. Update `server.py` to accept a parameter that lets the user choose which Soar rule file (`.soar`) to run on startup.

### Key Decisions & Architecture
- **I/O Link Technical Specifications (`product-management/`)**:
  - Authored comprehensive specification covering both the 5x5 Eaters-style topological input link (`io.input-link`) and the action output link (`io.output-link`).
  - Generated in two formats:
    - Microsoft Word: [`product-management/Soar_IO_Link_Specification.docx`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/Soar_IO_Link_Specification.docx)
    - Markdown: [`product-management/soar_io_link_specification.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/soar_io_link_specification.md)
- **Dynamic Soar File Selection in `server.py`**:
  - Added CLI arguments with `argparse`:
    - Positional argument: `python soar_bridge/server.py [file.soar]`
    - Named flags: `python soar_bridge/server.py --soar-file [file.soar]` or `-f [file.soar]`
    - Port & host flags: `--port -p` and `--host`
  - Added smart path resolver `resolve_soar_file()`, which automatically searches the current directory, project root, and the `soar_agents/` directory so users can provide relative paths or simple filenames.

---

## Conversation 8 (2026-10-27)

### User Requests
1. Explain why the production `top-state*propose*test-move` is not firing in `agent_level1.soar`.

### Key Findings & Fixes
- **Root Cause (Ungrounded RHS Action)**:
  - The proposal rule had the condition: `(state <s> -^status test-move-executed)`.
  - In Soar's production matching logic, a variable cannot be bound/grounded solely by a negated condition. Because there was no positive attribute on `<s>`, `<s>` was ungrounded, and the RHS action `(<s> ^operator <o> + >)` attempted to attach `<o>` to an ungrounded variable.
  - Soar's compiler rejected the rule at load time with `Attempted to add rule with ungrounded action(s)... (Ignoring production top-state*propose*test-move)` and caused `LoadProductions` to return `False`.
  - Because Soar discarded the rule, it never existed in production memory and never fired.
- **Fix Applied (`soar_agents/agent_level1.soar`)**:
  - Added positive condition `^io.output-link <ol>` (or `^type state`) to ground `<s>`.
- **Diagnostic Logging Hardening (`soar_bridge/sml_manager.py`)**:
  - Updated `sml_manager.py` to log `agent.GetLastErrorDescription()` when `LoadProductions` fails so compiler errors are immediately visible in the console.

---

## Conversation 9 (2026-10-27)

### User Requests
1. Fix how `move-to` command is implemented in the bridge / RPG Maker MZ:
   - Teleportation is NOT desired.
   - The character should use pathfinding to walk to that tile, exactly identical to a user clicking/tapping that tile in the user interface.

### Key Architecture Insights & Implementation
- **RPG Maker MZ Mouse/Touch Pathfinding Mechanism**:
  - When a player clicks or touches a map tile, RPG Maker (`Scene_Map.prototype.onMapTouch`) sets `$gameTemp.setDestination(x, y)`.
  - Each frame in `Game_Player.prototype.moveByInput`, if `$gameTemp.isDestinationValid()`, the engine runs `direction = this.findDirectionTo(x, y)` which executes built-in A* search across passable tiles.
  - The character steps in that direction via `this.executeMove(direction)`.
  - Each step taken calls `increaseSteps()`, which triggers SoarLink's `checkAndSendGridOnMove()`, sending updated 5x5 perception to Soar at each tile along the path.
  - The destination sprite cursor automatically displays on the destination tile while walking.
- **Changes in [`js/plugins/SoarLink.js`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/js/plugins/SoarLink.js)**:
  - Replaced `$gamePlayer.locate(targetX, targetY)` with `$gameTemp.setDestination(targetX, targetY)` for `move_to` / `move-to`.
  - Updated command queuing logic: `move-to` updates destination directly; queued directional moves wait until destination pathfinding is complete (`!$gameTemp.isDestinationValid()`).
  - Retained explicit `locate` / `teleport` commands for instant coordinate relocation when teleportation is explicitly intended.
- **Documentation Updated**:
  - Updated [`Readme.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/Readme.md).
  - Updated [`product-management/soar_io_link_specification.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/soar_io_link_specification.md) and [`product-management/Soar_IO_Link_Specification_Updated.docx`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/Soar_IO_Link_Specification_Updated.docx).

---

## Conversation 10 (2026-10-27)

### User Requests
1. Add appropriate `.gitignore` file to the project.

### Implementation Details
- Created [`.gitignore`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/.gitignore) tailored to the full tech stack:
  - **Python**: `__pycache__/`, `*.py[cod]`, virtual environments (`.venv/`, `venv/`), pytest/coverage artifacts.
  - **RPG Maker MZ**: Save files (`save/`, `*.rmmzsave`, `*.rpgsave`, `global.rmmzsave`, `config.rmmzsave`).
  - **Office / Documentation**: Word/Excel lock files (`~$*.docx`, `~$*.doc`, `*.tmp`).
  - **Node.js / JS**: `node_modules/`, `npm-debug.log*`.
  - **Operating Systems**: Windows (`Thumbs.db`, `Desktop.ini`), macOS (`.DS_Store`, `._*`), Linux backup files.
  - **IDEs**: `.idea/`, `.vscode/*` (with configuration exceptions preserved).
  - **Logs & Scratch**: `*.log`, `scratch/`.
- Updated [`.gitignore`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/.gitignore) reference in [`Readme.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/Readme.md).

