# Implementation Plan: Integrating `SoarNarrateLLM` with the Soar-RPG Maker Bridge

**Date**: 2026-11-21  
**Document**: `product-management/soar_narrate_llm_integration_plan.md`  
**Status**: Proposed

---

## 1. Context & Objective

Integrate [`soar_bridge/soar_narrate_llm.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/soar_narrate_llm.py) (`SoarNarrateLLM`) into the Python SML Bridge ([`soar_bridge/sml_manager.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/sml_manager.py) and [`soar_bridge/server.py`](file:///c:/Users/genef/Documents/FoxyAdventureGames/VideoGamePrototypes/SoarRPG/soar_bridge/server.py)) to generate natural-language narratives from episodic event segments posted by the Soar agent to `io.output-link`:

1. **`^narrate` Output-Link Command**:
   - When the Soar agent posts `(<ol> ^narrate <n>)` (e.g., `(<n> ^goal <goal-name> ^start <start-cycle> ^end <end-cycle>)`) to `io.output-link`:
     - Extract and serialize the WMEs under `^narrate` into the Soar WME string format expected by `SoarNarrateLLM.produce_next_segment(wme_str)`:
       `(<id> ^end <end> ^goal <goal> ^start <start>)`
     - Call `narrate_llm.produce_next_segment(wme_str)`.
     - Mark the `^narrate` command with `^status complete` on `io.output-link` so Soar can retract it and advance to the next segment.
2. **`^close-narration` Output-Link Command**:
   - When the Soar agent posts `(<ol> ^close-narration <cn>)` to `io.output-link`:
     - Run `narrate_llm.build_narrative()` to assemble the complete narrative text from all collected segments.
     - Write the resulting narrative to a timestamped log file: `logs/narrative_TIMESTAMP.txt` (e.g., `logs/narrative_20261121_123515.txt`).
     - Mark `^close-narration` with `^status complete` on `io.output-link`.

---

## 2. Architecture & Component Design

```
+-------------------------------------------------------------------------+
|                           Soar Agent (.soar)                            |
|  1. (<ol> ^narrate <n>) (<n> ^goal <g> ^start <s> ^end <e>)             |
|  2. (<ol> ^close-narration <cn>)                                        |
+------------------------------------+------------------------------------+
                                     |
                           Python SML Output-Link
                                     v
+-------------------------------------------------------------------------+
|              SoarSMLManager (soar_bridge/sml_manager.py)                |
|  - Detects command name == "narrate" or "close-narration"               |
|  - Serializes <n> and its child WMEs to Soar WME syntax:                |
|      "(<id> ^end 329 ^goal achieve-find-chest ^start 6)"                |
|  - Marks command with cmd.AddStatusComplete()                           |
+------------------------------------+------------------------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
|         SoarBridgeServer & SoarNarrateLLM (soar_narrate_llm.py)         |
|  - On "narrate":                                                        |
|      segment_text = narrate_llm.produce_next_segment(wme_str)           |
|      Logs generated segment with [OUTPUT] [NARRATIVE]                   |
|  - On "close-narration":                                                |
|      full_story = narrate_llm.build_narrative()                         |
|      Writes full_story to logs/narrative_<TIMESTAMP>.txt                |
+-------------------------------------------------------------------------+
```

### 2.1 WME Extraction & Formatting in `SoarSMLManager` (`soar_bridge/sml_manager.py`)

When `get_pending_commands()` iterates over `io.output-link` commands:
- For any command, in addition to parsing flat attributes into `cmd_dict`, we will also construct the canonical Soar WME string representation of the command identifier (and any nested child WMEs if a sub-identifier is attached under `^narrate`):
  - **Direct attributes on `^narrate <id>`**:
    ```soar
    (<ol> ^narrate <n>)
    (<n> ^goal achieve-find-chest ^start 6 ^end 329)
    ```
    Serializes to:
    `"(N42 ^end 329 ^goal achieve-find-chest ^start 6)"`
  - **Nested segment identifier under `^narrate`** (e.g. `(<ol> ^narrate <n>) (<n> ^segment <seg>) (<seg> ^goal ... ^start ... ^end ...)`):
    If `^narrate` has a child that is itself an Identifier (`child.IsIdentifier()`), serialize that child Identifier's WMEs so both flat and nested `^narrate` structures work seamlessly.
  - Attach `"wme_string": wme_str` to `cmd_dict`.

### 2.2 `SoarNarrateLLM` Refinements (`soar_bridge/soar_narrate_llm.py`)

Inspecting `soar_bridge/soar_narrate_llm.py`, there are two small details to ensure smooth runtime execution:
1. **Extracting String Text from `result["messages"][-1]`**:
   - Line 48 currently reads: `result = result["messages"][-1].content_blocks` (or `.content`).
   - In LangChain, `.content_blocks` is a list of dicts (e.g., `[{'type': 'text', 'text': '...'}]`), whereas `str.join(" ", self.narrative)` in `build_narrative()` expects `self.narrative` to be a list of `str`!
   - We will normalize the extracted response so that if `result["messages"][-1].content` is a string (or if `content_blocks` contains text blocks), `produce_next_segment()` always appends and returns a clean `str`.
2. **Lazy Initialization & Error Handling**:
   - Instantiate `SoarNarrateLLM` inside `SoarBridgeServer` (with graceful error logging if `ANTHROPIC_API_KEY` or LangChain dependencies are missing) so the bridge server can always boot cleanly.

### 2.3 Routing in `SoarBridgeServer` (`soar_bridge/server.py`)

Create a helper method `_process_agent_commands(websocket, commands)` called both in `handle_message("grid_update")` and in `_poll_pending_commands_loop()` (when stepping manually in `SoarJavaDebugger`):
1. **If `cmd["command"] == "narrate"`**:
   - Extract `wme_str = cmd.get("wme_string")`.
   - Call `segment = await asyncio.to_thread(self.narrate_llm.produce_next_segment, wme_str)` (using `asyncio.to_thread` so the synchronous LLM network call does not block the WebSocket event loop).
   - Log `[OUTPUT] [NARRATIVE] Segment generated: {segment}`.
2. **If `cmd["command"] in ("close-narration", "close_narration")`**:
   - Call `full_narrative = self.narrate_llm.build_narrative()`.
   - Format `timestamp = time.strftime("%Y%m%d_%H%M%S")`.
   - Write `full_narrative` to `logs/narrative_{timestamp}.txt` (or project root / `logs/` as configured).
   - Log `[IMPORTANT] [OUTPUT] [NARRATIVE] Final narrative written to logs/narrative_{timestamp}.txt`.
3. **For all RPG Maker movement/action commands (`move`, `move-to`, `locate`, `interact`, `advance-text`)**:
   - Dispatch `agent_command` envelope over WebSocket to RPG Maker as before (skipping WebSocket dispatch for bridge-internal `narrate` and `close-narration` commands).

---

## 3. Step-by-Step Implementation Phases

### Phase 1: WME Serializer in `soar_bridge/sml_manager.py`
1. Add `_format_wme_command(cmd)` helper to serialize a Soar `Identifier` on `io.output-link` (excluding `^status complete`) into `(<id> ^attr1 val1 ^attr2 val2 ...)`.
2. Support both direct attributes on `^narrate <id>` and nested child identifiers (e.g. `^narrate.segment <seg>`).
3. Include `"wme_string"` in the command dictionary returned by `get_pending_commands()`.

### Phase 2: Harden `soar_bridge/soar_narrate_llm.py`
1. Ensure `produce_next_segment(wme: str) -> str` extracts a plain string from the LangChain message response before appending to `self.narrative`.
2. Add an optional `reset()` method to clear `self.narrative` after `close-narration` if a second narration run occurs in the same session.

### Phase 3: Bridge Command Handler in `soar_bridge/server.py`
1. Initialize `SoarNarrateLLM` in `SoarBridgeServer`.
2. Intercept `narrate` and `close-narration` in both automatic (`grid_update`) and manual-debugger (`_poll_pending_commands_loop`) command processing paths.
3. On `close-narration`, save the output of `build_narrative()` to `logs/narrative_<TIMESTAMP>.txt` (and log the full narrative to the console).

### Phase 4: Verification & Documentation
1. Verify end-to-end execution by posting simulated `^narrate` and `^close-narration` WMEs to `io.output-link`, confirming `produce_next_segment()` receives the formatted WME string and `close-narration` writes `narrative_<TIMESTAMP>.txt`.
2. Update `product-management/soar_io_link_specification.md`, `Readme.md`, and `memory.md`.
