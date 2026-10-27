# Soar Cognitive Architecture: Input-Link & Output-Link Technical Specification

**Document Version**: 1.0.0  
**Project**: SoarRPG (RPG Maker MZ / Soar 9.6.5 Integration)  
**Location**: `product-management/soar_io_link_specification.md`  
**Word Export**: `product-management/Soar_IO_Link_Specification.docx`  

---

## 1. System Overview & Cognitive Loop

The SoarRPG bridge connects the **RPG Maker MZ** game engine to the **Soar Cognitive Architecture (v9.6.5)** using Python SML (`Python_sml_ClientInterface`) over a local WebSocket pipe (`ws://127.0.0.1:9009`).

In every cycle of interaction:
1. **Perception**: RPG Maker extracts the player's active position and a 5x5 tile perception window (radius 2), evaluated for passability.
2. **Input Phase**: The Python SML bridge updates Working Memory Elements (WMEs) under `io.input-link` and increments `^step-id`.
3. **Elaboration & Proposal**: Soar elaboration rules fire, and operators are proposed based on the perceived grid.
4. **Decision Phase**: An operator is selected (e.g., directional move, coordinate relocation, or wait).
5. **Application & Output Phase**: The selected operator places commands onto `io.output-link`.
6. **Action Execution**: Python SML parses the output commands, marks them with `^status complete`, and dispatches them via WebSocket to RPG Maker, where `$gamePlayer` executes the action.
7. **Cleanup**: On the subsequent cycle, Soar rules retract the completed command from `io.output-link`.

```
+------------------------------------+          WebSocket JSON          +------------------------------------+
|           RPG Maker MZ             | <------------------------------> |         Python SML Bridge          |
|  - $gamePlayer Movement            |      Perception Grid Updates     |  - WME Graph Builder               |
|  - Passability Scanner (Radius 2)  |      Agent Action Commands       |  - Output Command Parser           |
|  - Action Queue & Dispatcher       |                                  |  - SML Event Print Callbacks       |
+------------------------------------+                                  +-----------------+------------------+
                                                                                          |
                                                                                Python SML C-API
                                                                                          v
                                                                        +------------------------------------+
                                                                        |        Soar Kernel & Agent         |
                                                                        |  - io.input-link  (5x5 Grid Graph) |
                                                                        |  - io.output-link (Action Commands)|
                                                                        +------------------------------------+
```

---

## 2. Input-Link Specification (`io.input-link`)

The `io.input-link` provides the cognitive agent with real-time awareness of its environment. It models an **Eaters-style interconnected topological grid** with an expansion radius of 2 (a 5x5 grid of 25 cells).

### 2.1 Root Structure

```text
(state <s> ^io.input-link <il>)
(<il> ^step-id <int>
      ^my-location <c00>
      ^cell_<dx>_<dy> <cell>
      ^boundary <bnd>)
```

### 2.2 Global Attributes on `input-link`

| Attribute | Type | Description |
| :--- | :--- | :--- |
| `^step-id` | `Integer` | Monotonically increasing step counter. Incremented on every incoming perception update from RPG Maker. Used by Soar rules as a change-detection sentinel. |
| `^my-location` | `Identifier` | Points to the center cell `(0, 0)` representing the current position of the player character (`$gamePlayer`). |
| `^boundary` | `Identifier` | Shared boundary sentinel representing impassable terrain outside the 5x5 perception window. |
| `^cell_<dx>_<dy>` | `Identifier` | References to each off-center cell where $dx, dy \in \{-2, -1, 0, 1, 2\}$ and $(dx, dy) \neq (0, 0)$. |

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
(<cell> ^content <"passable" | "impassable">
        ^north <neighbor_cell | boundary>
        ^south <neighbor_cell | boundary>
        ^east  <neighbor_cell | boundary>
        ^west  <neighbor_cell | boundary>)
```

1. **`^content`**:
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

Cells at $dy = -2$ link `^north` to `<bnd>`.  
Cells at $dy = +2$ link `^south` to `<bnd>`.  
Cells at $dx = -2$ link `^west` to `<bnd>`.  
Cells at $dx = +2$ link `^east` to `<bnd>`.  

---

### 2.6 Perception Grid Matrix & Offsets Map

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
- Smooth tile movement animation begins, and `increaseSteps()` fires upon completion to transmit updated perception.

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
- The player character animates and walks tile-by-tile toward the target tile.
- For each step taken along the path, `Game_Player.prototype.increaseSteps()` triggers `checkAndSendGridOnMove()`, transmitting fresh perception grid updates back to Soar at each position along the journey.
- Touch/mouse destination cursor sprite appears on the target tile while walking.

---

#### Command 3: Instant Teleportation / Relocation (`^locate` / `^teleport`)
Bypasses pathfinding and instantly teleports the character to specific map coordinates (useful for map resets, emergency repositions, or cutscene transfers).

**Soar WME Structure**:
```text
(state <s> ^io.output-link <ol>)
(<ol> ^locate <loc>)
(<loc> ^x <integer>
       ^y <integer>)
```
*(Also recognizes command name `^teleport`)*

| Parameter | Type | Valid Values | Description |
| :--- | :--- | :--- | :--- |
| `^x` | `Integer` | Valid map X coordinate | Target X position on active map. |
| `^y` | `Integer` | Valid map Y coordinate | Target Y position on active map. |

**RPG Maker Execution**:
- Clears any pending `$gameTemp` destination.
- Calls `$gamePlayer.locate(x, y)`.
- Instantly teleports the character without stepping animations or intermediate pathfinding.

---

### 3.2 Output Command Lifecycle & Handshake

To maintain cognitive consistency and prevent duplicate command dispatching, commands follow a strict multi-phase lifecycle:

```
+-----------------------------------------------------------------------------------------+
|                                    1. PROPOSAL & APPLICATION                            |
| Soar rule detects condition and creates: (<ol> ^move <m>) (<m> ^direction left)        |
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
| Python SML calls cmd.AddStatusComplete(), adding (<m> ^status complete) to WME graph     |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                  4. WEBSOCKET DISPATCH TO RPG                           |
| Server sends { "type": "agent_command", "payload": { "command": "move", ... } }         |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                 5. RPG MAKER EXECUTION & QUEUE                          |
| Plugin receives command; if $gamePlayer is moving, queues action; else executes immediately |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                                6. OUTPUT-LINK RETRACTION (SOAR)                         |
| On next decision cycle, cleanup rule matches (<m> ^status complete) and retracts <m>   |
+-----------------------------------------------------------------------------------------+
```

---

### 3.3 Reference Soar Productions

#### 1. Propose & Apply Move Left
```soar
sp {top-state*propose*move-left
   (state <s> ^io.input-link.my-location <loc>
              ^io.output-link <ol>
             -^status move-left-executed)
-->
   (<s> ^operator <o> + >)
   (<o> ^name move-left)
}

sp {top-state*apply*move-left
   (state <s> ^operator.name move-left
              ^io.output-link <ol>)
-->
   (<ol> ^move <m>)
   (<m> ^direction left)
   (<s> ^status move-left-executed)
   (write (crlf) |[SOAR AGENT] Dispatched move-left command to RPG Maker.| (crlf))
}
```

#### 2. Propose & Apply Move-To (Pathfinding Navigation)
```soar
sp {top-state*propose*move-to-target
   (state <s> ^io.output-link <ol>
             -^status pathfinding-dispatched)
-->
   (<s> ^operator <o> +)
   (<o> ^name navigate-to-target
        ^x 5
        ^y 10)
}

sp {top-state*apply*move-to-target
   (state <s> ^operator <o>
              ^io.output-link <ol>)
   (<o> ^name navigate-to-target
        ^x <tx>
        ^y <ty>)
-->
   (<ol> ^move-to <mt>)
   (<mt> ^x <tx>
         ^y <ty>)
   (<s> ^status pathfinding-dispatched)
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

#### 4. Default Wait Operator (Prevents State No-Change Impasses)
```soar
sp {top-state*propose*wait
   (state <s> ^attribute state
              ^choices none
             -^operator.name wait)
-->
   (<s> ^operator <o>)
   (<o> ^name wait)
}

sp {top-state*apply*wait*random
   (state <s> ^operator <o>)
   (<o> ^name wait)
-->
   (<o> ^random elaboration)
}
```

---

## 4. Bridge Server CLI Parameters

The Python SML bridge server ([`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py)) accepts command-line parameters allowing the operator to select which Soar agent production file (`.soar`) to load on startup.

### 4.1 CLI Syntax

```powershell
python soar_bridge\server.py [positional_file] [-f SOAR_FILE] [--host HOST] [-p PORT]
```

### 4.2 Parameter Options

| Argument | Flag | Default | Description |
| :--- | :--- | :--- | :--- |
| `positional_file` | Positional | `None` | Optional positional argument specifying the `.soar` file. |
| `--soar-file` | `-f` | `soar_agents/grid_monitor.soar` | Explicit flag specifying the `.soar` file path or filename. |
| `--host` | | `127.0.0.1` | Local IP address for the WebSocket listener. |
| `--port` | `-p` | `9009` | Port for the WebSocket server. |
| `--help` | `-h` | | Displays CLI usage instructions. |

### 4.3 Intelligent File Resolution

The server automatically resolves files using three fallbacks:
1. Exact or relative path from working directory (e.g. `soar_agents/grid_monitor.soar`).
2. Relative to project root.
3. Automatically searches within the `soar_agents/` directory if only a filename is passed (e.g. `grid_monitor.soar`).

### 4.4 Usage Examples

```powershell
# 1. Run with default agent file:
python soar_bridge\server.py

# 2. Run with named flag:
python soar_bridge\server.py -f my_agent.soar
python soar_bridge\server.py --soar-file soar_agents/custom_agent.soar

# 3. Run with positional filename:
python soar_bridge\server.py custom_agent.soar

# 4. Run on custom port:
python soar_bridge\server.py -f grid_monitor.soar -p 9010
```
