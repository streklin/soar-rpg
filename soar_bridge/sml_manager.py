import os
import sys
import logging
from typing import Optional, Dict, Any, List
from soar_bridge.config import SOAR_BIN, SOAR_HOME, DEFAULT_AGENT_NAME, DEFAULT_SOAR_AGENT_FILE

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
    including the radius-2 (5x5) perception grid and elaboration execution.
    """
    def __init__(self, agent_name: str = DEFAULT_AGENT_NAME, agent_file: str = DEFAULT_SOAR_AGENT_FILE, radius: int = 2):
        self.agent_name = agent_name
        self.agent_file = agent_file
        self.radius = radius
        self.kernel = None
        self.agent = None
        self.sml = None
        self._is_initialized = False
        self._print_callback_id = None

        # WME Graph references
        self.my_location_id = None
        self.boundary_cell_id = None
        self.step_wme = None
        self.x_wme = None
        self.y_wme = None
        self.step_counter = 0

        # Maps (dx, dy) -> { 'id': Identifier, 'content_wme': StringElement }
        self.cells = {}

    def _setup_sml_environment(self) -> None:
        if not os.path.isdir(SOAR_BIN):
            raise FileNotFoundError(f"Soar bin directory not found at: {SOAR_BIN}")

        if SOAR_BIN not in sys.path:
            sys.path.insert(0, SOAR_BIN)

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
            # Suppress internal trace noise; only explicit write commands print
            self.agent.ExecuteCommandLine("watch 0")

            # Initialize the radius-2 (5x5, 25 cells) Eaters-style perception grid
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

            self._is_initialized = True
            logger.info(f"Soar SML initialized successfully. Agent '{self.agent_name}' and 5x5 grid (radius {self.radius}) ready.")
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
        """
        il = self.agent.GetInputLink()
        logger.info(f"Building radius-{self.radius} perception grid WME graph on input-link...")

        # 1. Tracking WMEs
        self.step_counter = 0
        self.step_wme = self.agent.CreateIntWME(il, "step-id", self.step_counter)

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
                    self.x_wme = self.agent.CreateIntWME(self.my_location_id, "x", 0)
                    self.y_wme = self.agent.CreateIntWME(self.my_location_id, "y", 0)
                else:
                    cell_id = self.agent.CreateIdWME(il, f"cell_{dx}_{dy}")

                content_wme = self.agent.CreateStringWME(cell_id, "content", "passable")
                self.cells[(dx, dy)] = {
                    "id": cell_id,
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

        self.agent.Commit()
        logger.info(f"Perception grid topology (radius {self.radius}, {len(self.cells)} cells) constructed.")

    def update_grid(self, grid_dict: Dict[str, Any], center_dict: Optional[Dict[str, int]] = None) -> Dict[str, str]:
        """
        Updates the perception grid state in Soar's working memory:
        1. Updates x and y coordinates on my-location.
        2. Increments step-id on input-link.
        3. Updates cell passability.
        4. Commits changes and runs 1 Soar decision cycle, firing elaboration rules.
        """
        if not self._is_initialized or not self.agent:
            raise RuntimeError("Cannot update grid: Soar SML is not initialized.")

        # Update center coordinates if provided
        if center_dict:
            cx = center_dict.get("x")
            cy = center_dict.get("y")
            if cx is not None and self.x_wme:
                self.agent.Update(self.x_wme, int(cx))
            if cy is not None and self.y_wme:
                self.agent.Update(self.y_wme, int(cy))

        # Increment step counter
        self.step_counter += 1
        if self.step_wme:
            self.agent.Update(self.step_wme, self.step_counter)

        # Update cell passabilities
        updated_state = {}
        for (dx, dy), cell_data in self.cells.items():
            key = f"{dx},{dy}"
            new_status = grid_dict.get(key, "passable")
            if isinstance(new_status, dict):
                new_status = new_status.get("content", "passable")
            new_status = "impassable" if str(new_status).lower() in ("impassable", "wall", "blocked", "false") else "passable"

            content_wme = cell_data["content_wme"]
            if content_wme.GetValue() != new_status:
                self.agent.Update(content_wme, new_status)

            updated_state[key] = new_status

        # Commit WME changes
        self.agent.Commit()

        # Step Soar: cycle 1 for input/proposal, and cycle 2 if operator application generates output
        self.agent.RunSelf(1)
        if self.agent.GetNumberCommands() == 0:
            self.agent.RunSelf(1)

        return updated_state

    def get_pending_commands(self) -> List[Dict[str, Any]]:
        """
        Parses commands from Soar's io.output-link (e.g., move direction, move-to x/y).
        Marks processed commands with ^status complete in working memory so Soar rules can retract them.
        """
        if not self._is_initialized or not self.agent:
            return []

        commands = []
        num_commands = self.agent.GetNumberCommands()
        for i in range(num_commands):
            cmd = self.agent.GetCommand(i)
            cmd_name = cmd.GetCommandName()
            cmd_dict = {"command": cmd_name}

            for j in range(cmd.GetNumberChildren()):
                child = cmd.GetChild(j)
                attr = child.GetAttribute()
                val = child.GetValueAsString()
                try:
                    if val.isdigit() or (val.startswith("-") and val[1:].isdigit()):
                        val = int(val)
                except Exception:
                    pass
                cmd_dict[attr] = val

            commands.append(cmd_dict)
            logger.info(f"Retrieved Soar output command: {cmd_dict}")
            cmd.AddStatusComplete()

        if commands:
            self.agent.Commit()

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
            "grid_cells_count": len(self.cells),
            "current_grid": grid_summary
        }

    def shutdown(self) -> None:
        logger.info("Shutting down Soar SML Manager...")
        if self.kernel:
            try:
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
                self._is_initialized = False
        logger.info("Soar SML Manager shutdown complete.")
