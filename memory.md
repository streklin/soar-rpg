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

---

## Conversation 11 (2026-11-05)

### User Requests
1. Enhance the bridge between Soar and RPG Maker so Soar knows:
   - Whether there are events it can see (within the 5x5 perception grid) that it can interact with.
   - What the names (and coordinates/metadata) of those events are, attached directly under `io.input-link` (`^event <e>`).
   - Whether a text window is displayed (NPC/event talking) and what the speaker and text being displayed are (`^text-window <tw>`).
   - Support output-link commands (`^interact`, `^advance-text`) so Soar can interact with events and advance/dismiss open text windows.

### Key Decisions & Architecture
- **Implementation Plan**:
  - Created [`product-management/event_and_text_window_implementation_plan.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/event_and_text_window_implementation_plan.md).
- **RPG Maker Plugin Enhancements ([`js/plugins/SoarLink.js`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/js/plugins/SoarLink.js))**:
  - Added `getVisibleInteractiveEvents(radius)` which scans all tiles in the 5x5 perception window, filters for active, non-erased, interactive events (triggers `0`, `1`, `2` with executable commands `list().length > 1`), and extracts `{ id, name, note, x, y, dx, dy, trigger }`.
  - Added `getTextWindowState()` and `Window_Message` hooks (`startMessage` and `terminateMessage`) to capture real-time dialogue state `{ status: "open" | "closed", speaker: "...", text: "..." }`.
  - Upgraded `checkAndSendGridOnMove()` with a state signature check (`_computeStateSignature`) so that any change in player position, visible events (e.g., an event being erased), or text window status/content immediately triggers a `grid_update` over WebSocket.
  - Added `interact` and `advance-text` / `dismiss-text` output command handlers in `_dispatchCommand()`.
- **Python SML Bridge Enhancements ([`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py) & [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py))**:
  - Added `^interactive-events-present <"true" | "false">` on `io.input-link`.
  - Dynamically builds/updates `^event <ev>` WMEs under `io.input-link` with `^id`, `^name`, `^note`, `^x`, `^y`, `^dx`, `^dy`.
  - Added persistent `^text-window <tw>` WME under `io.input-link` with `^status <"open" | "closed">`, `^speaker <string>`, and `^text <string>`.
- **Verification & Documentation**:
  - Updated [`soar_agents/grid_monitor.soar`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_agents/grid_monitor.soar) and [`soar_bridge/test_client.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/test_client.py), verifying end-to-end WME creation and rule firing.
  - Updated [`product-management/soar_io_link_specification.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/soar_io_link_specification.md) and [`Readme.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/Readme.md).

---

## Conversation 12 (2026-11-05)

### User Requests
1. Diagnose why the `move-to-unvisited` operator is never proposed in [`soar_agents/agent_level1.soar`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_agents/agent_level1.soar).

### Key Findings
- **Primary Cause — Off-center grid cells did not have `^x` and `^y` attributes**:
  - In [`agent_level1.soar`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_agents/agent_level1.soar#L78-L92), `top-state*propose*move-to-unvisited` tests `(<loc> ^<< north south east west >> <d>)` followed by `(<d> ^x <x> ^y <y>)`.
  - In [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L140-L153), `^x` and `^y` WMEs were only created on the center cell `^my-location` (`dx == 0, dy == 0`), while neighbor cells (`cell_dx_dy`) only had `^content`, `^north`, `^south`, `^east`, and `^west`. Because `<d>` lacked `^x` and `^y`, the condition `(<d> ^x <x> ^y <y>)` never matched.
- **Secondary Issues Identified in `agent_level1.soar`**:
  1. **Negated Conjunction Bug**: `-(<s> ^visited.x <x> ^visited.y <y>)` is parsed by Soar as two independent path checks (`-(<s> ^visited <v1>) (<v1> ^x <x>)` and `-(<s> ^visited <v2>) (<v2> ^y <y>)`), meaning once any tile with the same X and any other tile with the same Y are visited, `<x>,<y>` is falsely considered visited. It should use a single shared variable: `-{(<s> ^visited <v>) (<v> ^x <x> ^y <y>)}`.
  2. **Infinite `mark-visited` Proposal**: `top-state*propose*mark-visited` has no negated condition checking if the current location is already visited (`-{(<s> ^visited <v>) (<v> ^x <x> ^y <y>)}`), and proposes with best preference (`+ >`), which perpetually preempts `move-to-unvisited` (`+`).

### Resolution (Option 1 Applied)
- Updated [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py) so every cell in the 5x5 perception grid is initialized with `^x` and `^y` WMEs and updated dynamically (`cx + dx`, `cy + dy`) on each `update_grid()` call.
- Grounded `(<loc> ^x <x> ^y <y>)` in `top-state*propose*mark-visited` in [`soar_agents/agent_level1.soar`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_agents/agent_level1.soar#L100-L110).
- Verified with `SoarSMLManager(agent_file='soar_agents/agent_level1.soar')` that `[SOAR AGENT] Proposed move to univisited!` fires immediately.
- Updated [`soar_bridge/run_bridge.bat`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/run_bridge.bat) to forward CLI arguments (`%*`) to `server.py`.
- Updated `resolve_soar_file()` in [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L24-L48) to automatically try appending `.soar` if omitted on the command line (e.g. `agent_level1`), and added a warning log in [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L122-L123) when a specified `.soar` file is not found.

---

## Conversation 13 (2026-11-05)

### User Requests
1. Enable interaction with `SoarJavaDebugger` to debug Soar programs efficiently.

### Key Decisions & Architecture
- **Automatic Debugger Spawning (`--debugger` / `-d`)**:
  - Updated [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L139-L150) to support `spawn_debugger=True`, calling `self.agent.SpawnDebugger(listener_port, jar_path)` pointing to `C:\Users\genef\Documents\SOAR\bin\SoarJavaDebugger.jar` on the kernel's SML listener port (`12121`), and setting `watch 1` so full traces appear in the debugger.
  - Added cleanup via `self.agent.KillDebugger()` on server shutdown.
- **Manual Debugger Stepping Mode (`--manual-step` / `-m`)**:
  - Added `--manual-step` (`-m`) flag to [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L228-L246) and [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L387-L390). When enabled, incoming perception updates from RPG Maker update `io.input-link` WMEs (`Commit()`) without auto-running `RunSelf(1)`, allowing the developer to click `Step`, `Run 1`, or `Run` inside `SoarJavaDebugger` at their own pace.
  - Added background command polling (`_poll_pending_commands_loop` in [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L182-L202)) so that whenever an operator applies in `SoarJavaDebugger` and writes a command to `io.output-link`, the Python bridge immediately picks it up and dispatches it to RPG Maker.
- **JNI Dependent Library Fix (`Java_sml_ClientInterface.dll -> Soar.dll`)**:
  - `os.add_dll_directory(SOAR_BIN)` only applies to the Python process itself and is not inherited by child processes (`javaw` spawned by `SpawnDebugger`), causing `Java_sml_ClientInterface.dll: Can't find dependent libraries` when looking for `Soar.dll`.
  - Fixed in [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L77-L83) and [`soar_bridge/run_bridge.bat`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/run_bridge.bat) by prepending `C:\Users\genef\Documents\SOAR\bin` to `os.environ["PATH"]` and setting `os.environ["SOAR_HOME"] = SOAR_BIN` before initializing SML or spawning the debugger.

---

## Conversation 14 (2026-11-07)

### User Requests
1. Provide an `^is-moving` parameter on `io.input-link` so Soar knows whether a movement / `move-to` action is still being executed by RPG Maker.

### Key Decisions & Architecture
- **RPG Maker Plugin ([`js/plugins/SoarLink.js`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/js/plugins/SoarLink.js#L377-L410))**:
  - Computed `is_moving = Boolean($gamePlayer.isMoving() || $gameTemp.isDestinationValid())` and included it in `getPerceptionGrid()`.
  - Added `is_moving` to `_computeStateSignature(gridData)` so that the moment the player finishes walking / pathfinding (`is_moving` transitions from `true` to `false`), RPG Maker automatically sends a `grid_update` to the bridge.
- **Python SML Bridge ([`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L194-L195) & [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L105-L120))**:
  - Initialized `(<il> ^is-moving "false")` on `io.input-link` and updated it (`"true"` or `"false"`) on every `update_grid()` call.
  - Updated `update_grid()` in [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L407-L416) to step up to `10` decision cycles (breaking early as soon as `GetNumberCommands() > 0`) so multi-step mental bookkeeping (`update-map` -> `mark-visited` -> subgoaling into `explore` -> `move-to-frontier`) completes in a single perception update.

---

## Conversation 15 (2026-11-10)

### User Requests
1. Add logging to the bridge:
   - Log all Input and Output actions with a timestamp.
   - Tag a log entry as `[IMPORTANT]` if the agent sees an event for the first time, or loses sight of an event it could see before.

### Key Decisions & Architecture
- **Event Visibility Transition Tracking ([`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L59-L64))**:
  - Added `seen_events_ever` (tracks all unique events `id:name` ever perceived during the session) and `previously_visible_events` (tracks events visible on the immediately preceding step).
  - On every `_update_events_wmes()` call, computes `last_event_transitions`:
    - `first_time_seen`: events in the current 5x5 perception grid that have never been seen before.
    - `lost_sight`: events that were visible on the previous step (`previously_visible_events`) but are no longer visible in the current 5x5 perception grid.
- **Timestamped Input & Output Action Logging ([`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L25-L38) & [`soar_bridge/config.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/config.py#L19))**:
  - Configured dual logging to both terminal stdout and `logs/bridge_actions.log` (customizable via `--log-file` / `-l`) with millisecond timestamps (`[YYYY-MM-DD HH:MM:SS.mmm]`).
  - Logs every incoming perception update as `[INPUT]` (prefixed with `[IMPORTANT]` when `first_time_seen` or `lost_sight` is non-empty, plus dedicated `[IMPORTANT] [INPUT]` lines detailing the exact event seen for the first time or lost sight of).
  - Logs every outgoing Soar command as `[OUTPUT]` with timestamp and step ID.
  - Also forwards `important` and `event_transitions` in `grid_ack` so [`js/plugins/SoarLink.js`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/js/plugins/SoarLink.js#L115-L128) logs timestamped `[IMPORTANT]` entries in the RPG Maker DevTools console.

---

## Conversation 16 (2026-11-15)

### User Requests
1. Activate Soar's **Episodic Memory (EpMem)** on agent creation using an in-memory database and clearing any existing episodes.

### Key Decisions & Architecture
- **Soar 9.6.5 EpMem Command Verification & Integration ([`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L141-L148))**:
  - In Python SML (`Python_sml_ClientInterface`), the method is `agent.ExecuteCommandLine(...)`, and in Soar 9.6.5 the exact CLI flags for setting the database and clearing/re-initializing episodes are:
    1. `self.agent.ExecuteCommandLine("epmem --enable")` (`Episodic memory enabled.`)
    2. `self.agent.ExecuteCommandLine("epmem --set database memory")` (`database is now memory`)
    3. `self.agent.ExecuteCommandLine("epmem --init")` (`Episodic memory system re-initialized.`)
  - Executed these three commands during `SoarSMLManager.initialize()` immediately before constructing the input-link WMEs and loading productions.
  - Verified with `epmem --stats` that episodes (`Time: 6` after 5 decision cycles) are actively recorded in SQLite in-memory storage during agent execution.

---

## Conversation 17 (2026-11-21)

### User Requests
1. Integrate [`soar_bridge/soar_narrate_llm.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/soar_narrate_llm.py) (`SoarNarrateLLM`) with the Python SML bridge:
   - When the `narrate` command is posted to `io.output-link`, pass the WMEs in `narrate` to `produce_next_segment()`.
   - When the `close-narration` command is provided on `io.output-link`, run `build_narrative()` and output the results to a logfile `narrative_TIMESTAMP.txt` where `TIMESTAMP` is the current timestamp.
   - Generate an implementation plan first.

### Key Decisions & Architecture
- Authored implementation plan [`product-management/soar_narrate_llm_integration_plan.md`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/product-management/soar_narrate_llm_integration_plan.md) covering WME serialization on `io.output-link`, `SoarNarrateLLM` string extraction hardening, non-blocking async invocation in `SoarBridgeServer`, and timestamped file output (`logs/narrative_<TIMESTAMP>.txt`).
- **Implemented `SoarNarrateLLM` Bridge Integration**:
  - **WME Serialization ([`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L466-L561))**: Added `_serialize_identifier_wmes(ident)` to format any `io.output-link` command identifier (or nested child identifier) into canonical Soar WME syntax `(N1 ^end 329 ^goal achieve-find-chest ^start 6)` and attach `"wme_string"` to each command dictionary before marking `cmd.AddStatusComplete()`.
  - **LLM Output Normalization ([`soar_bridge/soar_narrate_llm.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/soar_narrate_llm.py#L40-L73))**: Updated `produce_next_segment()` to extract a plain string from LangChain's `content_blocks` / `content` so `build_narrative()` cleanly joins all generated segments with `" "`.
  - **Command Routing & Timestamped Narrative Log ([`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L97-L150))**: Added `_handle_output_commands()`, invoked on both `grid_update` and `_poll_pending_commands_loop()` (for manual debugger stepping):
    - On `narrate`: passes `cmd["wme_string"]` to `SoarNarrateLLM.produce_next_segment()`.
    - On `close-narration`: calls `SoarNarrateLLM.build_narrative()` and writes the completed narrative to `logs/narrative_<TIMESTAMP>.txt`.
  - **Duplicate Execution Guard (`^status complete`)**: Added `_is_command_already_completed(cmd)` and `processed_command_tags` tracking in [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L507-L545) (plus a `status == "complete"` check in [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L106-L125)) so any `narrate` or other output-link command that already has `^status complete` is skipped and only runs once per output-link lifecycle.
  - **Flat vs. Identifier Output-Link Command Support (`^close-narration true` vs. `^close-narration <cn>`)**: In Soar SML, `agent.GetNumberCommands()` / `agent.GetCommand(i)` only enumerates child **Identifiers** on `io.output-link` and ignores flat constant attributes like `(<ol> ^close-narration true)`. Updated [`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py#L583-L602) to also inspect direct non-Identifier children of `agent.GetOutputLink()` (deduplicated by `GetTimeTag()`), and updated [`soar_agents/soar_narrate_v3.soar`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_agents/soar_narrate_v3.soar#L394-L413) to use `(<ol> ^close-narration <cn>)` with a `-(<ol> ^close-narration)` proposal guard.
  - **Environment File (`.env`) Auto-Loading**: Added `load_dotenv(PROJECT_ROOT / ".env")` to [`soar_bridge/config.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/config.py#L1-L9) and [`soar_bridge/soar_narrate_llm.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/soar_narrate_llm.py#L1-L5) so `ANTHROPIC_API_KEY` is automatically loaded into `os.environ` at startup, and added `.env` to [`.gitignore`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/.gitignore#L115-L120).
  - **Per-Run Timestamped Log Folders (`logs/bridge_logs/` & `logs/narrative/`)**: Updated [`soar_bridge/config.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/config.py#L23-L28) and [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py#L128-L143) so each bridge run creates a dedicated startup-timestamped log file at `logs/bridge_logs/bridge_<TIMESTAMP>.log`, and `close-narration` writes narrative output files to `logs/narrative/narrative_<TIMESTAMP>.txt`.
















