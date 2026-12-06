import os
import sys
import queue
import logging
from typing import Optional, Dict, Any, List
from soar_bridge.config import (
    SOAR_BIN, SOAR_HOME, DEFAULT_AGENT_NAME, DEFAULT_SOAR_AGENT_FILE, MAX_DECISION_CYCLES_PER_UPDATE
)
from soar_bridge.event_names import parse_event_name, UNKNOWN_CLASS

logger = logging.getLogger("SoarSMLManager")

def _soar_print_callback(event_id, user_data, agent, message):
    """
    Directly streams Soar agent output (such as RHS write commands)
    to stdout / terminal in real time.
    """
    sys.stdout.write(message)
    sys.stdout.flush()

class SoarSMLManager:
    """
    Manages the lifecycle of the Soar Cognitive Architecture Kernel and Agent via Python SML,
    including the radius-2 (5x5) perception grid, visible interactive events, text window state,
    and elaboration/operator execution.
    """
    def __init__(
        self,
        agent_name: str = DEFAULT_AGENT_NAME,
        agent_file: str = DEFAULT_SOAR_AGENT_FILE,
        radius: int = 2,
        spawn_debugger: bool = False,
        manual_step: bool = False
    ):
        self.agent_name = agent_name
        self.agent_file = agent_file
        self.radius = radius
        self.spawn_debugger = spawn_debugger
        self.manual_step = manual_step
        self.kernel = None
        self.agent = None
        self.sml = None
        self._is_initialized = False
        self._print_callback_id = None
        self._debugger_spawned = False

        # WME Graph references
        self.my_location_id = None
        self.boundary_cell_id = None
        self.step_wme = None
        self.is_moving_wme = None
        self.game_over_wme = None
        self.current_is_moving = "false"
        self.x_wme = None
        self.y_wme = None
        self.step_counter = 0

        # Maps (dx, dy) -> { 'id': Identifier, 'content_wme': StringElement }
        self.cells = {}

        # Interactive Events WME tracking
        self.events_present_wme = None
        self.event_wme_ids = []
        # Currently visible objects as ^seen WMEs, keyed by "id:full-name". Unlike ^event, these keep
        # the same identifier for as long as the object stays in view.
        self.seen_wmes: Dict[str, Dict[str, Any]] = {}
        self._warned_unknown_names = set()
        self.current_events = []
        self.seen_events_ever = {}        # Maps event_key -> event_dict (events seen at least once)
        self.previously_visible_events = {}  # Maps event_key -> event_dict (events visible on previous step)
        self.last_event_transitions = {
            "first_time_seen": [],
            "lost_sight": [],
            "newly_visible_again": []
        }

        # Text Window WME tracking
        self.text_window_id = None
        self.tw_status_wme = None
        self.tw_speaker_wme = None
        self.tw_text_wme = None
        self.current_text_window = {
            "status": "closed",
            "speaker": "none",
            "text": "none"
        }

        # Health WME tracking (^health ^hp ^max-hp), created on the first update that includes health
        self.health_id = None
        self.hp_wme = None
        self.max_hp_wme = None
        self.current_health = None

        # Track already-processed output-link command timetag/identifiers so a command
        # with ^status complete is never executed more than once per output-link lifecycle
        self.processed_command_tags = set()

        # Debugger mode: output-link commands are collected inside a kernel callback that fires after
        # each output phase (while the kernel is paused), instead of being polled from the server's
        # thread in the middle of a debugger-driven run. See enable_output_capture().
        self._output_capture_cb_id = None
        self._captured_commands: "queue.Queue[Dict[str, Any]]" = queue.Queue()

    def _setup_sml_environment(self) -> None:
        if not os.path.isdir(SOAR_BIN):
            raise FileNotFoundError(f"Soar bin directory not found at: {SOAR_BIN}")

        if SOAR_BIN not in sys.path:
            sys.path.insert(0, SOAR_BIN)

        # Ensure SOAR_BIN is on the process PATH and SOAR_HOME is set so child processes
        # (such as SoarJavaDebugger.jar loading Java_sml_ClientInterface.dll -> Soar.dll)
        # can resolve dependent native DLLs on Windows.
        current_path = os.environ.get("PATH", "")
        if SOAR_BIN.lower() not in current_path.lower():
            os.environ["PATH"] = f"{SOAR_BIN}{os.pathsep}{current_path}"
        os.environ["SOAR_HOME"] = SOAR_BIN

        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(SOAR_BIN)
                logger.info(f"Registered DLL directory: {SOAR_BIN}")
            except Exception as e:
                logger.warning(f"Failed to add DLL directory '{SOAR_BIN}': {e}")

    def initialize(self) -> bool:
        if self._is_initialized:
            logger.info("Soar SML Kernel is already initialized.")
            return True

        logger.info(f"Initializing Soar SML from: {SOAR_BIN}")
        self._setup_sml_environment()

        try:
            import Python_sml_ClientInterface as sml
            self.sml = sml
        except ImportError as e:
            logger.error(f"Failed to import Python_sml_ClientInterface: {e}")
            raise

        try:
            logger.info("Creating Soar Kernel in new thread...")
            self.kernel = self.sml.Kernel.CreateKernelInNewThread()
            if not self.kernel or self.kernel.HadError():
                error_msg = self.kernel.GetLastErrorDescription() if self.kernel else "Unknown kernel creation error"
                raise RuntimeError(f"Soar kernel creation failed: {error_msg}")

            logger.info(f"Creating Soar Agent '{self.agent_name}'...")
            self.agent = self.kernel.CreateAgent(self.agent_name)
            if not self.agent:
                raise RuntimeError(f"Failed to create agent: {self.agent_name}")

            # Register print event so (write ...) outputs stream to terminal
            self._print_callback_id = self.agent.RegisterForPrintEvent(
                self.sml.smlEVENT_PRINT,
                _soar_print_callback,
                None
            )
            # Suppress internal trace noise in Python stdout if not using debugger;
            # if spawning debugger, set watch 1 so debugger sees full trace
            if self.spawn_debugger:
                self.agent.ExecuteCommandLine("watch 1")
            else:
                self.agent.ExecuteCommandLine("watch 0")

            # Activate and initialize Episodic Memory (EpMem) in-memory database
            epmem_enable_res = self.agent.ExecuteCommandLine("epmem --enable").strip()
            epmem_db_res = self.agent.ExecuteCommandLine("epmem --set database memory").strip()
            epmem_init_res = self.agent.ExecuteCommandLine("epmem --init").strip()
            logger.info(
                f"Episodic Memory configured: [{epmem_enable_res} | {epmem_db_res} | {epmem_init_res}]"
            )

            # Initialize the radius-2 (5x5, 25 cells) Eaters-style perception grid, event links, and text-window
            self._init_grid_wmes()

            # Load agent productions (.soar rule file) if present
            if self.agent_file and os.path.isfile(self.agent_file):
                logger.info(f"Loading Soar productions from: {self.agent_file}")
                result = self.agent.LoadProductions(self.agent_file)
                if result:
                    logger.info("Soar productions loaded successfully.")
                else:
                    err_desc = self.agent.GetLastErrorDescription() or "Unknown Soar syntax or load error."
                    logger.error(f"Failed to load Soar productions from '{self.agent_file}':\n{err_desc}")
            else:
                logger.warning(f"Soar production file not found at '{self.agent_file}'! No rules were loaded.")

            # Optionally launch SoarJavaDebugger connected to this kernel
            if self.spawn_debugger:
                jar_path = os.path.join(SOAR_BIN, "SoarJavaDebugger.jar")
                listener_port = self.kernel.GetListenerPort()
                logger.info(f"Spawning SoarJavaDebugger on SML port {listener_port} (jar: {jar_path})...")
                self._debugger_spawned = self.agent.SpawnDebugger(listener_port, jar_path)
                if self._debugger_spawned:
                    logger.info("SoarJavaDebugger launched successfully!")
                else:
                    logger.warning(
                        f"SpawnDebugger returned False. You can still connect SoarJavaDebugger manually "
                        f"via Remote Connection -> 127.0.0.1 : {listener_port}"
                    )

            self._is_initialized = True
            sml_port = self.kernel.GetListenerPort()
            logger.info(
                f"Soar SML initialized successfully (SML Listener Port: {sml_port}). "
                f"Agent '{self.agent_name}' and 5x5 grid (radius {self.radius}) ready."
            )
            return True

        except Exception as e:
            logger.error(f"Error during Soar SML initialization: {e}")
            self.shutdown()
            raise

    def _init_grid_wmes(self) -> None:
        """
        Creates an interconnected grid graph under input-link.my-location:
        - For radius=2, creates 25 cells (dx, dy in [-2, 2])
        - Center cell (0, 0) is attached as ^my-location
        - step-id on input-link to track changes
        - x and y on my-location
        - Each cell connects to north, south, east, and west neighbors
        - Outer border edges link to a boundary cell with ^content impassable
        - ^interactive-events-present ("true" | "false") on input-link
        - ^seen (<k> ^class ^name ^full-name ^id ^x ^y ^dx ^dy ^reachable) per visible object (added in _update_seen_wmes)
        - ^text-window (<tw> ^status "closed" ^speaker "none" ^text "none") on input-link
        """
        il = self.agent.GetInputLink()
        logger.info(f"Building radius-{self.radius} perception grid WME graph on input-link...")

        # 1. Tracking WMEs
        self.step_counter = 0
        self.step_wme = self.agent.CreateIntWME(il, "step-id", self.step_counter)
        self.current_is_moving = "false"
        self.is_moving_wme = self.agent.CreateStringWME(il, "is-moving", self.current_is_moving)
        # ^game-over true once RPG Maker reaches its Game Over scene (chest opened, or party dead)
        self.game_over_wme = self.agent.CreateStringWME(il, "game-over", "false")

        # 2. Boundary Cell for edge connections outside the perception window
        self.boundary_cell_id = self.agent.CreateIdWME(il, "boundary")
        self.agent.CreateStringWME(self.boundary_cell_id, "content", "impassable")

        # 3. Instantiate cells for dx, dy in [-radius, radius]
        self.cells = {}
        r = self.radius
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx == 0 and dy == 0:
                    cell_id = self.agent.CreateIdWME(il, "my-location")
                    self.my_location_id = cell_id
                else:
                    cell_id = self.agent.CreateIdWME(il, f"cell_{dx}_{dy}")

                cell_x_wme = self.agent.CreateIntWME(cell_id, "x", dx)
                cell_y_wme = self.agent.CreateIntWME(cell_id, "y", dy)
                if dx == 0 and dy == 0:
                    self.x_wme = cell_x_wme
                    self.y_wme = cell_y_wme

                content_wme = self.agent.CreateStringWME(cell_id, "content", "passable")
                self.cells[(dx, dy)] = {
                    "id": cell_id,
                    "x_wme": cell_x_wme,
                    "y_wme": cell_y_wme,
                    "content_wme": content_wme
                }

        # 4. Interconnect each cell with north, south, east, and west connections
        for (dx, dy), cell_data in self.cells.items():
            cell_id = cell_data["id"]

            # North (dy - 1)
            north_neighbor = self.cells.get((dx, dy - 1))
            target_north = north_neighbor["id"] if north_neighbor else self.boundary_cell_id
            self.agent.CreateSharedIdWME(cell_id, "north", target_north)

            # South (dy + 1)
            south_neighbor = self.cells.get((dx, dy + 1))
            target_south = south_neighbor["id"] if south_neighbor else self.boundary_cell_id
            self.agent.CreateSharedIdWME(cell_id, "south", target_south)

            # East (dx + 1)
            east_neighbor = self.cells.get((dx + 1, dy))
            target_east = east_neighbor["id"] if east_neighbor else self.boundary_cell_id
            self.agent.CreateSharedIdWME(cell_id, "east", target_east)

            # West (dx - 1)
            west_neighbor = self.cells.get((dx - 1, dy))
            target_west = west_neighbor["id"] if west_neighbor else self.boundary_cell_id
            self.agent.CreateSharedIdWME(cell_id, "west", target_west)

        # 5. Interactive Events Presence Flag
        self.events_present_wme = self.agent.CreateStringWME(il, "interactive-events-present", "false")
        self.event_wme_ids = []
        self.seen_wmes = {}

        # 6. Text Window WME Structure
        self.text_window_id = self.agent.CreateIdWME(il, "text-window")
        self.tw_status_wme = self.agent.CreateStringWME(self.text_window_id, "status", "closed")
        self.tw_speaker_wme = self.agent.CreateStringWME(self.text_window_id, "speaker", "none")
        self.tw_text_wme = self.agent.CreateStringWME(self.text_window_id, "text", "none")

        self.agent.Commit()
        logger.info(f"Perception grid topology (radius {self.radius}, {len(self.cells)} cells), events, and text-window WMEs constructed.")

    def _update_events_wmes(self, events_list: List[Dict[str, Any]]) -> None:
        il = self.agent.GetInputLink()

        # Destroy previous ^event WME subtrees
        for ev_id in self.event_wme_ids:
            self.agent.DestroyWME(ev_id)
        self.event_wme_ids.clear()

        has_events = "true" if (events_list and len(events_list) > 0) else "false"
        if self.events_present_wme and self.events_present_wme.GetValue() != has_events:
            self.agent.Update(self.events_present_wme, has_events)

        sanitized_events = []
        current_visible_map = {}
        if events_list:
            for ev in events_list:
                ev_id_val = int(ev.get("id", 0))
                ev_name = str(ev.get("name", f"Event_{ev_id_val}"))
                ev_note = str(ev.get("note", ""))
                ev_x = int(ev.get("x", 0))
                ev_y = int(ev.get("y", 0))
                ev_dx = int(ev.get("dx", 0))
                ev_dy = int(ev.get("dy", 0))
                # Older plugin versions don't send "reachable"; assume reachable.
                ev_reachable = "false" if ev.get("reachable", True) is False else "true"
                ev_class, ev_short_name = parse_event_name(ev_name)
                if ev_class == UNKNOWN_CLASS and ev_name not in self._warned_unknown_names:
                    self._warned_unknown_names.add(ev_name)
                    logger.warning(
                        f"[INPUT] Event name '{ev_name}' (id={ev_id_val}) doesn't match '<type> <id>' "
                        f"for a known type; it will appear on the input-link as ^class {UNKNOWN_CLASS}."
                    )

                ev_wme_id = self.agent.CreateIdWME(il, "event")
                self.agent.CreateIntWME(ev_wme_id, "id", ev_id_val)
                self.agent.CreateStringWME(ev_wme_id, "name", ev_name)
                if ev_note:
                    self.agent.CreateStringWME(ev_wme_id, "note", ev_note)
                self.agent.CreateIntWME(ev_wme_id, "x", ev_x)
                self.agent.CreateIntWME(ev_wme_id, "y", ev_y)
                self.agent.CreateIntWME(ev_wme_id, "dx", ev_dx)
                self.agent.CreateIntWME(ev_wme_id, "dy", ev_dy)

                self.event_wme_ids.append(ev_wme_id)
                ev_record = {
                    "id": ev_id_val,
                    "name": ev_name,
                    "class": ev_class,
                    "short_name": ev_short_name,
                    "note": ev_note,
                    "x": ev_x,
                    "y": ev_y,
                    "dx": ev_dx,
                    "dy": ev_dy,
                    "reachable": ev_reachable
                }
                sanitized_events.append(ev_record)
                ev_key = f"{ev_id_val}:{ev_name}"
                current_visible_map[ev_key] = ev_record

        self._update_seen_wmes(current_visible_map)

        # Compute event visibility transitions (first-time seen vs. lost sight)
        first_time_seen = []
        newly_visible_again = []
        lost_sight = []

        for ev_key, ev_record in current_visible_map.items():
            if ev_key not in self.seen_events_ever:
                self.seen_events_ever[ev_key] = ev_record
                first_time_seen.append(ev_record)
            elif ev_key not in self.previously_visible_events:
                newly_visible_again.append(ev_record)

        for prev_key, prev_record in self.previously_visible_events.items():
            if prev_key not in current_visible_map:
                lost_sight.append(prev_record)

        self.previously_visible_events = current_visible_map
        self.last_event_transitions = {
            "first_time_seen": first_time_seen,
            "lost_sight": lost_sight,
            "newly_visible_again": newly_visible_again
        }
        self.current_events = sanitized_events

    def _update_seen_wmes(self, visible: Dict[str, Dict[str, Any]]) -> None:
        """
        Keeps one (<il> ^seen <k>) per currently visible object:
            (<k> ^class chest ^name A ^full-name |chest A| ^id 1 ^x ^y ^dx ^dy ^reachable true)
        ^reachable false means the object is in view but the player can't currently get to it
        (e.g. a switch seen through a closed door).
        An object that stays in view keeps the same <k>, with only its coordinates updated, so rules
        matching it don't retract and re-fire every step. <k> is removed when the object leaves view.
        """
        il = self.agent.GetInputLink()

        for key in [k for k in self.seen_wmes if k not in visible]:
            self.agent.DestroyWME(self.seen_wmes.pop(key)["id"])

        for key, rec in visible.items():
            entry = self.seen_wmes.get(key)
            if entry is None:
                seen_id = self.agent.CreateIdWME(il, "seen")
                self.agent.CreateStringWME(seen_id, "class", rec["class"])
                self.agent.CreateStringWME(seen_id, "name", rec["short_name"])
                self.agent.CreateStringWME(seen_id, "full-name", rec["name"])
                self.agent.CreateIntWME(seen_id, "id", rec["id"])
                self.seen_wmes[key] = {
                    "id": seen_id,
                    **{
                        attr: self.agent.CreateIntWME(seen_id, attr, rec[attr])
                        for attr in ("x", "y", "dx", "dy")
                    },
                    "reachable": self.agent.CreateStringWME(seen_id, "reachable", rec["reachable"]),
                }
            else:
                for attr in ("x", "y", "dx", "dy"):
                    if entry[attr].GetValue() != rec[attr]:
                        self.agent.Update(entry[attr], rec[attr])
                if entry["reachable"].GetValue() != rec["reachable"]:
                    self.agent.Update(entry["reachable"], rec["reachable"])

    def _update_health_wmes(self, health_dict: Dict[str, Any]) -> None:
        """
        Maintains (<il> ^health <h>) (<h> ^hp <int> ^max-hp <int>) for the party leader.
        Created on the first update that carries health, so agents see no ^health until the
        game sends it.
        """
        try:
            hp = int(health_dict.get("hp"))
            max_hp = int(health_dict.get("max_hp", hp))
        except (TypeError, ValueError):
            return
        if self.health_id is None:
            il = self.agent.GetInputLink()
            self.health_id = self.agent.CreateIdWME(il, "health")
            self.hp_wme = self.agent.CreateIntWME(self.health_id, "hp", hp)
            self.max_hp_wme = self.agent.CreateIntWME(self.health_id, "max-hp", max_hp)
        else:
            if self.hp_wme.GetValue() != hp:
                self.agent.Update(self.hp_wme, hp)
            if self.max_hp_wme.GetValue() != max_hp:
                self.agent.Update(self.max_hp_wme, max_hp)
        self.current_health = {"hp": hp, "max_hp": max_hp}

    def _update_text_window_wmes(self, text_window_dict: Optional[Dict[str, Any]]) -> None:
        if not text_window_dict:
            status = "closed"
            speaker = "none"
            text = "none"
        else:
            raw_status = str(text_window_dict.get("status", "closed")).lower()
            status = "open" if raw_status in ("open", "true", "active", "1") else "closed"
            raw_speaker = str(text_window_dict.get("speaker", "")).strip()
            raw_text = str(text_window_dict.get("text", "")).strip()
            speaker = raw_speaker if (status == "open" and raw_speaker) else "none"
            text = raw_text if (status == "open" and raw_text) else "none"

        if self.tw_status_wme and self.tw_status_wme.GetValue() != status:
            self.agent.Update(self.tw_status_wme, status)
        if self.tw_speaker_wme and self.tw_speaker_wme.GetValue() != speaker:
            self.agent.Update(self.tw_speaker_wme, speaker)
        if self.tw_text_wme and self.tw_text_wme.GetValue() != text:
            self.agent.Update(self.tw_text_wme, text)

        self.current_text_window = {
            "status": status,
            "speaker": speaker,
            "text": text
        }

    def update_grid(
        self,
        grid_dict: Dict[str, Any],
        center_dict: Optional[Dict[str, int]] = None,
        events_list: Optional[List[Dict[str, Any]]] = None,
        text_window_dict: Optional[Dict[str, Any]] = None,
        is_moving: Optional[bool] = None,
        health_dict: Optional[Dict[str, Any]] = None,
        game_over: Optional[bool] = None
    ) -> Dict[str, str]:
        """
        Updates the perception grid state, visible interactive events, and text window state
        in Soar's working memory:
        1. Updates x and y coordinates on my-location and all grid cells.
        2. Increments step-id and updates is-moving ("true" | "false") on input-link.
        3. Updates cell passability.
        4. Updates visible interactive events (^interactive-events-present and ^event WMEs).
        5. Updates text window WME (^text-window ^status ^speaker ^text).
        6. Commits changes and runs Soar decision cycles, firing elaboration and operator rules.
        """
        if not self._is_initialized or not self.agent:
            raise RuntimeError("Cannot update grid: Soar SML is not initialized.")

        # Update center coordinates and all cell (x, y) coordinates if provided
        cx = center_dict.get("x") if center_dict else None
        cy = center_dict.get("y") if center_dict else None

        # Increment step counter
        self.step_counter += 1
        if self.step_wme:
            self.agent.Update(self.step_wme, self.step_counter)

        # Update is-moving flag on input-link
        if is_moving is not None:
            moving_str = "true" if str(is_moving).lower() in ("true", "1", "moving", "yes") else "false"
            self.current_is_moving = moving_str
            if self.is_moving_wme and self.is_moving_wme.GetValue() != moving_str:
                self.agent.Update(self.is_moving_wme, moving_str)

        if game_over is not None and self.game_over_wme:
            game_over_str = "true" if game_over is True else "false"
            if self.game_over_wme.GetValue() != game_over_str:
                self.agent.Update(self.game_over_wme, game_over_str)

        # Update cell coordinates and passabilities
        updated_state = {}
        for (dx, dy), cell_data in self.cells.items():
            if cx is not None and cell_data.get("x_wme"):
                target_x = int(cx) + dx
                if cell_data["x_wme"].GetValue() != target_x:
                    self.agent.Update(cell_data["x_wme"], target_x)
            if cy is not None and cell_data.get("y_wme"):
                target_y = int(cy) + dy
                if cell_data["y_wme"].GetValue() != target_y:
                    self.agent.Update(cell_data["y_wme"], target_y)

            key = f"{dx},{dy}"
            new_status = grid_dict.get(key, "passable")
            if isinstance(new_status, dict):
                new_status = new_status.get("content", "passable")
            new_status = str(new_status).lower()
            if new_status in ("impassable", "wall", "blocked", "false"):
                new_status = "impassable"
            elif new_status == "unreachable":
                new_status = "unreachable"
            else:
                new_status = "passable"

            content_wme = cell_data["content_wme"]
            if content_wme.GetValue() != new_status:
                self.agent.Update(content_wme, new_status)

            updated_state[key] = new_status

        # Update visible interactive events on input-link
        if events_list is not None:
            self._update_events_wmes(events_list)
        else:
            self.last_event_transitions = {
                "first_time_seen": [],
                "lost_sight": [],
                "newly_visible_again": []
            }

        # Update text window state on input-link
        if text_window_dict is not None:
            self._update_text_window_wmes(text_window_dict)

        # Update the agent's health on input-link
        if health_dict is not None:
            self._update_health_wmes(health_dict)

        # Commit WME changes
        self.agent.Commit()

        # Step Soar automatically unless manual_step mode is enabled (for interactive debugger stepping).
        # Run up to MAX_DECISION_CYCLES_PER_UPDATE decision cycles so internal bookkeeping operators
        # (e.g., update-map, mark-visited, complete-objective, subgoaling into problem spaces) can complete,
        # stopping immediately once an output-link command is generated.
        if not self.manual_step:
            produced_output = self.run_until_output()
            if not produced_output and self.current_is_moving == "false":
                # RPG Maker won't send another update until something changes, so if the agent
                # still had work to do, it is now stalled. Usually harmless (agent genuinely idle).
                logger.warning(
                    f"[STALL?] Step #{self.step_counter}: no output-link command after "
                    f"{MAX_DECISION_CYCLES_PER_UPDATE} decision cycles while the player is idle; "
                    f"the agent will not run again until the next perception update."
                )

        return updated_state

    def run_until_output(self, max_cycles: int = MAX_DECISION_CYCLES_PER_UPDATE) -> bool:
        """
        Runs up to max_cycles decision cycles, stopping as soon as the agent puts a command on the
        output-link. Returns True if a command was produced.
        """
        for _ in range(max_cycles):
            self.agent.RunSelf(1)
            if self.agent.GetNumberCommands() > 0:
                return True
        return False

    @property
    def decision_cycle(self) -> int:
        """
        Soar's decision-cycle count. Episodic memory records one episode per decision cycle
        (trigger dc), so this is the same clock as epmem present-id, which the agent uses for
        the ^start / ^end of narrative segments.
        """
        try:
            return int(self.agent.GetDecisionCycleCounter()) if self.agent else 0
        except Exception:
            return 0

    def _serialize_identifier_wmes(self, ident) -> str:
        """
        Formats a Soar Identifier and its children into a canonical Soar WME string:
        e.g., "(N42 ^end 329 ^goal achieve-find-chest ^start 6)"
        If the Identifier has a single child that is itself an Identifier (such as
        (<ol> ^narrate <n>) (<n> ^segment <seg>) (<seg> ^goal ... ^start ... ^end ...)),
        unwraps and formats that child Identifier so both flat and nested ^narrate
        commands produce the expected WME string.
        """
        target_id = ident
        non_status_children = []
        for j in range(ident.GetNumberChildren()):
            child = ident.GetChild(j)
            if child.GetAttribute() != "status":
                non_status_children.append(child)

        if len(non_status_children) == 1 and non_status_children[0].IsIdentifier():
            nested_id = non_status_children[0].ConvertToIdentifier()
            if nested_id is not None:
                target_id = nested_id

        id_symbol = target_id.GetValueAsString() or target_id.GetIdentifierName()
        pairs = []
        for j in range(target_id.GetNumberChildren()):
            child = target_id.GetChild(j)
            attr = child.GetAttribute()
            if attr == "status":
                continue
            val = child.GetValueAsString()
            pairs.append((attr, val))

        pairs.sort(key=lambda item: item[0])
        if pairs:
            attrs_str = " ".join(f"^{attr} {val}" for attr, val in pairs)
            return f"({id_symbol} {attrs_str})"
        return f"({id_symbol})"

    def _is_command_already_completed(self, cmd) -> bool:
        """
        Checks if a command Identifier on io.output-link already has (^status complete)
        or has already been processed in a prior output-link read.
        """
        timetag = cmd.GetTimeTag()
        if timetag in self.processed_command_tags:
            return True

        status_val = cmd.GetParameterValue("status")
        if status_val and str(status_val).lower() == "complete":
            self.processed_command_tags.add(timetag)
            return True

        for j in range(cmd.GetNumberChildren()):
            child = cmd.GetChild(j)
            if child.GetAttribute() == "status" and str(child.GetValueAsString()).lower() == "complete":
                self.processed_command_tags.add(timetag)
                return True

        return False

    def get_pending_commands(self) -> List[Dict[str, Any]]:
        """
        Parses commands from Soar's io.output-link (e.g., move, move-to, interact,
        advance-text, narrate, close-narration).
        Skips any command whose status is already 'complete' so each command only executes once.
        Marks newly processed commands with ^status complete in working memory so Soar rules can retract them.
        """
        if not self._is_initialized or not self.agent:
            return []

        commands = []
        num_commands = self.agent.GetNumberCommands()
        for i in range(num_commands):
            cmd = self.agent.GetCommand(i)
            if self._is_command_already_completed(cmd):
                continue

            cmd_name = cmd.GetCommandName()
            cmd_dict = {
                "command": cmd_name,
                "wme_string": self._serialize_identifier_wmes(cmd)
            }

            for j in range(cmd.GetNumberChildren()):
                child = cmd.GetChild(j)
                attr = child.GetAttribute()
                if child.IsIdentifier():
                    sub_id = child.ConvertToIdentifier()
                    if sub_id is not None:
                        for k in range(sub_id.GetNumberChildren()):
                            sub_child = sub_id.GetChild(k)
                            sub_attr = sub_child.GetAttribute()
                            sub_val = sub_child.GetValueAsString()
                            try:
                                if sub_val.isdigit() or (sub_val.startswith("-") and sub_val[1:].isdigit()):
                                    sub_val = int(sub_val)
                            except Exception:
                                pass
                            cmd_dict[sub_attr] = sub_val
                else:
                    val = child.GetValueAsString()
                    try:
                        if val.isdigit() or (val.startswith("-") and val[1:].isdigit()):
                            val = int(val)
                    except Exception:
                        pass
                    cmd_dict[attr] = val

            self.processed_command_tags.add(cmd.GetTimeTag())
            commands.append(cmd_dict)
            logger.info(f"[OUTPUT] Retrieved Soar output-link command: {cmd_dict}")
            # The command is already recorded as processed, so if marking it fails it must still be
            # returned and handled; an exception here used to discard it (and any later commands).
            try:
                cmd.AddStatusComplete()
            except Exception as e:
                logger.warning(
                    f"[OUTPUT] Could not mark '{cmd_name}' ^status complete ({e}); the agent may keep "
                    f"waiting on it.", exc_info=True
                )

        # Also inspect direct children of io.output-link in case a command was added
        # as a flat constant WME (e.g., (<ol> ^close-narration true)) rather than an Identifier
        ol = self.agent.GetOutputLink()
        if ol is not None:
            for k in range(ol.GetNumberChildren()):
                child = ol.GetChild(k)
                if child is None:
                    # The output-link changed while being read (e.g. the agent is being run from
                    # the debugger at the same time); pick up anything missed on the next poll.
                    break
                if not child.IsIdentifier():
                    timetag = child.GetTimeTag()
                    if timetag in self.processed_command_tags:
                        continue
                    self.processed_command_tags.add(timetag)
                    attr_name = child.GetAttribute()
                    val_str = child.GetValueAsString()
                    cmd_dict = {
                        "command": attr_name,
                        "value": val_str,
                        "wme_string": f"(output-link ^{attr_name} {val_str})"
                    }
                    commands.append(cmd_dict)
                    logger.info(f"[OUTPUT] Retrieved Soar flat output-link command: {cmd_dict}")

        if commands:
            try:
                self.agent.Commit()
            except Exception as e:
                logger.warning(f"[OUTPUT] Commit after marking commands complete failed: {e}", exc_info=True)

        return commands

    def enable_output_capture(self) -> None:
        """
        Collect output-link commands from a kernel update callback (after all output phases) rather
        than having the server poll the output-link from its own thread.

        Used when the agent can be run by the debugger: polling then reads and modifies the
        output-link (GetCommand / AddStatusComplete / Commit) while the kernel is mid-run on another
        thread, which has hung the kernel and the debugger. Inside this callback the kernel is paused
        waiting for us, so nothing else touches the output-link. Commands are queued for the server
        to handle (LLM narration, dispatch to RPG Maker) without making SML calls of its own.
        """
        if self._output_capture_cb_id is not None or not self.kernel:
            return

        def _after_output(event_id, user_data, kernel, run_flags):
            try:
                for cmd in self.get_pending_commands():
                    self._captured_commands.put(cmd)
            except Exception as e:
                logger.warning(f"[OUTPUT] Error capturing output-link commands: {e}", exc_info=True)

        # Keep a reference so the Python callable isn't garbage-collected while registered.
        self._output_capture_handler = _after_output
        self._output_capture_cb_id = self.kernel.RegisterForUpdateEvent(
            self.sml.smlEVENT_AFTER_ALL_OUTPUT_PHASES, _after_output, None
        )
        logger.info("Output-link commands will be captured after each output phase (debugger-safe mode).")

    @property
    def output_capture_enabled(self) -> bool:
        return self._output_capture_cb_id is not None

    def drain_captured_commands(self) -> List[Dict[str, Any]]:
        """Returns commands captured by the output callback since the last call. Makes no SML calls."""
        commands = []
        while True:
            try:
                commands.append(self._captured_commands.get_nowait())
            except queue.Empty:
                return commands

    def get_status(self) -> Dict[str, Any]:
        grid_summary = {}
        if self._is_initialized and self.cells:
            for (dx, dy), cell_data in self.cells.items():
                grid_summary[f"{dx},{dy}"] = cell_data["content_wme"].GetValue()

        return {
            "initialized": self._is_initialized,
            "agent_name": self.agent_name if self.agent else None,
            "soar_home": SOAR_HOME,
            "soar_bin": SOAR_BIN,
            "agent_file": self.agent_file,
            "radius": self.radius,
            "step_id": self.step_counter,
            "is_moving": self.current_is_moving,
            "grid_cells_count": len(self.cells),
            "current_grid": grid_summary,
            "events": self.current_events,
            "text_window": self.current_text_window,
            "health": self.current_health
        }

    def shutdown(self) -> None:
        logger.info("Shutting down Soar SML Manager...")
        if self.kernel:
            try:
                if self.agent and self._debugger_spawned:
                    self.agent.KillDebugger()
                    self._debugger_spawned = False
                if self._output_capture_cb_id is not None:
                    self.kernel.UnregisterForUpdateEvent(self._output_capture_cb_id)
                    self._output_capture_cb_id = None
                if self.agent and self._print_callback_id is not None:
                    self.agent.UnregisterForPrintEvent(self._print_callback_id)
                    self._print_callback_id = None
                if self.agent and self.agent_name:
                    self.kernel.DestroyAgent(self.agent)
                self.kernel.Shutdown()
            except Exception as e:
                logger.warning(f"Error during Soar kernel shutdown: {e}")
            finally:
                self.kernel = None
                self.agent = None
                self.cells.clear()
                self.event_wme_ids.clear()
                self.seen_wmes.clear()
                self.health_id = self.hp_wme = self.max_hp_wme = None
                self.seen_events_ever.clear()
                self.previously_visible_events.clear()
                self.processed_command_tags.clear()
                self._is_initialized = False
        logger.info("Soar SML Manager shutdown complete.")
