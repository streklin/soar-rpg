import os
from pathlib import Path

# Base Paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOAR_HOME = r"C:\Users\genef\Documents\SOAR"
SOAR_HOME = os.environ.get("SOAR_HOME", DEFAULT_SOAR_HOME)
SOAR_BIN = os.path.join(SOAR_HOME, "bin")

# WebSocket Server Configuration
BRIDGE_HOST = os.environ.get("SOAR_BRIDGE_HOST", "127.0.0.1")
BRIDGE_PORT = int(os.environ.get("SOAR_BRIDGE_PORT", "9009"))

# Default Soar Agent & Rules Configuration
DEFAULT_AGENT_NAME = "SoarRPGAgent"
DEFAULT_SOAR_AGENT_FILE = str(PROJECT_ROOT / "soar_agents" / "grid_monitor.soar")

# Bridge Action & Perception Log File
DEFAULT_BRIDGE_LOG_FILE = str(PROJECT_ROOT / "logs" / "bridge_actions.log")
