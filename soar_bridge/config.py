import os
import time
from pathlib import Path
from dotenv import load_dotenv

# Base Paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Load environment variables (such as ANTHROPIC_API_KEY) from .env in project root
load_dotenv(PROJECT_ROOT / ".env")
DEFAULT_SOAR_HOME = r"C:\Users\genef\Documents\SOAR"
SOAR_HOME = os.environ.get("SOAR_HOME", DEFAULT_SOAR_HOME)
SOAR_BIN = os.path.join(SOAR_HOME, "bin")

# WebSocket Server Configuration
BRIDGE_HOST = os.environ.get("SOAR_BRIDGE_HOST", "127.0.0.1")
BRIDGE_PORT = int(os.environ.get("SOAR_BRIDGE_PORT", "9009"))

# Default Soar Agent & Rules Configuration
DEFAULT_AGENT_NAME = "SoarRPGAgent"
DEFAULT_SOAR_AGENT_FILE = str(PROJECT_ROOT / "soar_agents" / "grid_monitor.soar")

# Maximum Soar decision cycles run per grid_update (stops early once an output-link command
# appears). RPG Maker only sends updates when something changes, so if the agent needs more
# cycles than this to produce its next command while the player is standing still, it stalls
# until the next update. Completing a goal can take ~16 cycles of bookkeeping before the next
# move (closing / opening narrative segments, dropping goals completed out of order), so the
# cap leaves headroom; it costs nothing when a command appears early.
MAX_DECISION_CYCLES_PER_UPDATE = 30

# Object types the agent recognises in RPG Maker event names ("<type> <id>", e.g. "chest A").
# Events whose name doesn't start with one of these get ^class unknown on the input-link.
EVENT_CLASSES = ("chest", "door", "switch", "potion", "monster")
# Types whose events are named by type alone (e.g. every chest is just "chest"); they get ^name <type>.
UNNAMED_EVENT_CLASSES = ("chest",)

# Bridge & Narrative Log Directories and Startup-Timestamped Bridge Log File
STARTUP_TIMESTAMP = time.strftime("%Y%m%d_%H%M%S")
BRIDGE_LOGS_DIR = PROJECT_ROOT / "logs" / "bridge_logs"
NARRATIVE_LOGS_DIR = PROJECT_ROOT / "logs" / "narrative"
DEFAULT_BRIDGE_LOG_FILE = str(BRIDGE_LOGS_DIR / f"bridge_{STARTUP_TIMESTAMP}.log")

# Narrate the raw bridge log with LogNarrateLLM after the Soar narrative (log_narrative_*.txt).
# Turn off when using qwen3:4b, which can't produce a useful account from a ~45k-token log.
ENABLE_LOG_NARRATION = True
