# Implementation Plan: RPG Maker to Soar Cognitive Architecture Link

**Status**: Phase 1 & 2 Complete / Elaboration Terminal Monitor Active  
**Date**: 2026-10-26  
**Location**: `product-management/soar_rpgmaker_link_implementation_plan.md`  

---

## 1. Executive Summary & Objective

The objective of this project is to create an integrated pipeline connecting an RPG Maker project (MZ/MV running under NW.js/HTML5) with the **Soar Cognitive Architecture** (version 9.6.5, installed at `C:\Users\genef\Documents\SOAR`) using Python SML (`Python_sml_ClientInterface`).

### Current Directives & Milestones
1. **Phase 1 (Complete)**: Basic communication pipe, handshake protocol, process lifecycle, and client/server architecture.
2. **Phase 2 (Complete)**:
   - Extract a **5x5 grid of tiles (Radius = 2)** centered around the current active character (`$gamePlayer`).
   - Extract **passable / impassable** status for each of the 25 tiles.
   - Represent each cell in Soar with **north, south, east, and west** connections (Eaters environment topology).
3. **Phase 2.5 (Complete)**:
   - Authored Soar elaboration program (`soar_agents/grid_monitor.soar`) that monitors the input-link state and prints out the formatted 5x5 grid each time it changes.
   - Included default `wait` operator (`top-state*propose*wait` and `top-state*apply*wait*random`) to avoid state no-change impasses during cognitive cycle stepping.
   - Established live terminal streaming of Soar agent `(write ...)` execution via SML print event callbacks.

---

## 2. Architecture Overview

```mermaid
graph LR
    subgraph RPG Maker Environment [RPG Maker MZ / NW.js]
        GamePlayer[$gamePlayer Movement Hooks]
        GridExtractor[SoarLink.getPerceptionGrid - Radius 2]
        Plugin[js/plugins/SoarLink.js]
        GamePlayer --> GridExtractor --> Plugin
    end

    subgraph Communication Channel [Local WebSocket Pipe]
        WS[ws://127.0.0.1:9009]
        Plugin <-->|grid_update / grid_ack| WS
    end

    subgraph Python SML Bridge [soar_bridge]
        Server[soar_bridge/server.py]
        SMLManager[soar_bridge/sml_manager.py]
        WS <--> Server
        Server <--> SMLManager
    end

    subgraph Soar Cognitive Architecture [C:\Users\genef\Documents\SOAR]
        InputLink[input-link.my-location]
        GridGraph[5x5 Interconnected Cells N/S/E/W]
        ElaborationRule[soar_agents/grid_monitor.soar]
        WaitOp[Wait Operator]
        InputLink --> GridGraph
        GridGraph --> ElaborationRule
        WaitOp --> ElaborationRule
        ElaborationRule -->|smlEVENT_PRINT| SMLManager
    end

    SMLManager --> Terminal[Terminal Console Output]
```

---

## 3. Perception Grid & Soar Elaboration Specification

### 3.1. Grid Layout & Coordinates (Radius 2)
Centered around the active character $(cx, cy)$:
- $dx \in \{-2, -1, 0, 1, 2\}$ (columns from West to East)
- $dy \in \{-2, -1, 0, 1, 2\}$ (rows from North to South)
- Total cells: 25

```text
(-2, -2) | (-1, -2) | (0, -2) | (1, -2) | (2, -2)
---------+----------+---------+---------+---------
(-2, -1) | (-1, -1) | (0, -1) | (1, -1) | (2, -1)
---------+----------+---------+---------+---------
(-2,  0) | (-1,  0) | (0,  0) | (1,  0) | (2,  0)  <-- Center ($gamePlayer)
---------+----------+---------+---------+---------
(-2,  1) | (-1,  1) | (0,  1) | (1,  1) | (2,  1)
---------+----------+---------+---------+---------
(-2,  2) | (-1,  2) | (0,  2) | (1,  2) | (2,  2)
```

### 3.2. Passability Evaluation (RPG Maker)
Tile $(tx, ty)$ is considered **passable** if:
1. Within map boundaries (`$gameMap.isValid(tx, ty)`).
2. Allows passage in at least one direction (`$gameMap.isPassable(tx, ty, d)`).
3. No blocking event or NPC occupies the tile (`$gameMap.eventsXyNt(tx, ty)`).
Otherwise, it is marked as **impassable**.

### 3.3. Soar Working Memory Structure (Eaters Style)
- Root: `io.input-link.my-location` (points to center cell `(0, 0)`).
- Input link tracks `^step-id <step>` and center coordinates `^x <x> ^y <y>`.
- Each cell has:
  - `^content <passable|impassable>`
  - `^north <cell>`
  - `^south <cell>`
  - `^east  <cell>`
  - `^west  <cell>`
- Outer perimeter edges ($|dx|=2$ or $|dy|=2$) point to a shared `boundary` cell with `^content impassable`.

### 3.4. Impasse Prevention & Wait Operator
When `agent.RunSelf(1)` is executed, Soar runs a decision cycle. If no operator is proposed on the top state, Soar generates a state no-change impasse. To guarantee consistent stepping without infinite subgoaling:
- `top-state*propose*wait` proposes `operator <o> ^name wait` when state choices are none.
- `top-state*apply*wait*random` elaborates the wait operator to resolve it.

### 3.5. Soar Elaboration Rule (`soar_agents/grid_monitor.soar`)
```soar
sp {elaborate*acknowledge*data-received
    (state <s> ^io.input-link <il>)
    (<il> ^step-id <step>
          ^my-location <loc>)
    (<loc> ^x <cx> ^y <cy>)
-->
    (write (crlf)
           |>>> [SOAR AGENT] Perception Data Acknowledged! Step #| <step> | at Position [| <cx> |, | <cy> |] <<<| (crlf))
}
```

---

## 4. Communication Protocol Specification

### Supported Message Types
1. **`handshake` / `handshake_ack`**: Client handshake verifying Soar initialization and grid cells.
2. **`grid_update` (Client -> Server)**: Emitted when the character steps or teleports. Includes center coordinates and 9 cell statuses.
3. **`grid_ack` (Server -> Client)**: Confirmation including updated step ID and processed cells.
4. **`ping` / `pong`**: Heartbeat and latency telemetry.
5. **`status_query` / `status_response`**: Diagnostics for SML status and current WME states.

---

## 5. Implementation Phases & Roadmap

| Phase | Description | Status |
| :--- | :--- | :--- |
| **Phase 1: Pipe Setup** | Establish WebSocket bridge, SML initialization, handshake, and RPG Maker plugin. | **Complete** |
| **Phase 2: Perception Grid** | Extract 5x5 (radius 2) passable/impassable tiles around active character and build Eaters-style N/S/E/W graph in Soar input-link. | **Complete** |
| **Phase 2.5: Elaboration Monitor** | Soar elaboration rule acknowledging perception data with wait operators preventing impasses. | **Complete** |
| **Phase 3: Output Link & Actions** | Add output-link command parser (`move`, `move_to`/`locate`), WebSocket dispatch, and RPG Maker `$gamePlayer` movement execution. | **Complete** |
| **Phase 4: Cognitive Agent Behavior** | Author `.soar` production rules for autonomous navigation and decision-making. | Scheduled |

---

## 6. Verification and Acceptance Criteria
1. `soar_agents/grid_monitor.soar` loaded during agent initialization.
2. Print events hooked to terminal stdout via SML event callback.
3. Every `grid_update` increments `step-id`, runs Soar decision cycle, and triggers the acknowledgment elaboration.
4. When Soar generates `(move ^direction left)` on `io.output-link`:
   - Python SML bridge extracts the command and marks `^status complete`.
   - Python bridge sends `agent_command` over WebSocket to RPG Maker.
   - RPG Maker plugin executes `$gamePlayer.moveStraight(4)`, moving the character one tile to the left.
   - Soar rule retracts the completed command on the following cycle.
