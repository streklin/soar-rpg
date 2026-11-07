import asyncio
import json
import logging
import time
import sys
import argparse
from typing import Optional
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import websockets
from soar_bridge.config import BRIDGE_HOST, BRIDGE_PORT, DEFAULT_AGENT_NAME, DEFAULT_SOAR_AGENT_FILE
from soar_bridge.sml_manager import SoarSMLManager

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("SoarBridgeServer")

def resolve_soar_file(file_path: Optional[str]) -> Optional[str]:
    """
    Resolves a Soar rule file path against working directory, project root,
    or the soar_agents/ folder. Automatically appends .soar if omitted.
    """
    if not file_path:
        return None

    project_root = Path(__file__).resolve().parent.parent
    names_to_try = [file_path]
    if not file_path.lower().endswith(".soar"):
        names_to_try.append(f"{file_path}.soar")

    for name in names_to_try:
        p = Path(name)
        if p.is_file():
            return str(p.resolve())
        candidate = project_root / name
        if candidate.is_file():
            return str(candidate.resolve())
        candidate = project_root / "soar_agents" / name
        if candidate.is_file():
            return str(candidate.resolve())

    return str(Path(file_path).resolve())

class SoarBridgeServer:
    def __init__(
        self,
        host: str = BRIDGE_HOST,
        port: int = BRIDGE_PORT,
        agent_file: Optional[str] = None,
        spawn_debugger: bool = False,
        manual_step: bool = False
    ):
        self.host = host
        self.port = port
        resolved_file = resolve_soar_file(agent_file) if agent_file else DEFAULT_SOAR_AGENT_FILE
        self.sml_manager = SoarSMLManager(
            agent_name=DEFAULT_AGENT_NAME,
            agent_file=resolved_file,
            spawn_debugger=spawn_debugger,
            manual_step=manual_step
        )
        self.clients = set()

    def _create_envelope(self, msg_type: str, payload: dict) -> str:
        return json.dumps({
            "type": msg_type,
            "timestamp": int(time.time() * 1000),
            "payload": payload
        })

    async def handle_message(self, websocket, raw_message: str):
        try:
            data = json.loads(raw_message)
        except json.JSONDecodeError:
            logger.warning(f"Received malformed JSON: {raw_message[:100]}")
            await websocket.send(self._create_envelope("error", {"message": "Invalid JSON"}))
            return

        msg_type = data.get("type")
        payload = data.get("payload", {})

        if msg_type == "handshake":
            status = self.sml_manager.get_status()
            response = self._create_envelope("handshake_ack", {
                "status": "ready",
                "soar_initialized": status["initialized"],
                "agent_name": status["agent_name"],
                "grid_cells": status["grid_cells_count"],
                "client_info": payload
            })
            await websocket.send(response)
            logger.info(f"Handshake acknowledged for {websocket.remote_address}")

        elif msg_type == "grid_update":
            grid_data = payload.get("grid", {})
            center_info = payload.get("center", {})
            events_data = payload.get("events", [])
            text_window_data = payload.get("text_window", None)
            is_moving_data = payload.get("is_moving", False)
            try:
                updated_cells = self.sml_manager.update_grid(
                    grid_data,
                    center_dict=center_info,
                    events_list=events_data,
                    text_window_dict=text_window_data,
                    is_moving=is_moving_data
                )
                commands = self.sml_manager.get_pending_commands()
                response = self._create_envelope("grid_ack", {
                    "status": "updated",
                    "step_id": self.sml_manager.step_counter,
                    "center": center_info,
                    "is_moving": self.sml_manager.current_is_moving,
                    "cells": updated_cells,
                    "events_count": len(self.sml_manager.current_events),
                    "text_window": self.sml_manager.current_text_window,
                    "commands": commands
                })
                await websocket.send(response)
                logger.info(
                    f"Grid update processed for center {center_info} "
                    f"(Step #{self.sml_manager.step_counter}, is_moving={self.sml_manager.current_is_moving}, "
                    f"{len(updated_cells)} cells, {len(self.sml_manager.current_events)} events, "
                    f"text_window={self.sml_manager.current_text_window['status']})"
                )

                # Dispatch any Soar output-link commands to the client
                for cmd in commands:
                    logger.info(f"Dispatching Soar output command to client: {cmd}")
                    cmd_envelope = self._create_envelope("agent_command", cmd)
                    await websocket.send(cmd_envelope)
            except Exception as e:
                logger.error(f"Error applying grid update: {e}", exc_info=True)
                await websocket.send(self._create_envelope("error", {"message": str(e)}))

        elif msg_type in ("send_command", "agent_command"):
            logger.info(f"Forwarding command to connected clients: {payload}")
            cmd_envelope = self._create_envelope("agent_command", payload)
            for client in self.clients:
                try:
                    await client.send(cmd_envelope)
                except Exception as e:
                    logger.warning(f"Failed to forward command to client: {e}")

        elif msg_type == "ping":
            response = self._create_envelope("pong", {
                "client_timestamp": data.get("timestamp"),
                "server_timestamp": int(time.time() * 1000)
            })
            await websocket.send(response)

        elif msg_type == "status_query":
            status = self.sml_manager.get_status()
            response = self._create_envelope("status_response", status)
            await websocket.send(response)

        else:
            logger.info(f"Received unknown message type: '{msg_type}'")
            await websocket.send(self._create_envelope("ack", {
                "received_type": msg_type
            }))

    async def client_handler(self, websocket):
        client_address = websocket.remote_address
        self.clients.add(websocket)
        logger.info(f"Client connected: {client_address} (Total clients: {len(self.clients)})")

        try:
            async for message in websocket:
                await self.handle_message(websocket, message)
        except websockets.exceptions.ConnectionClosed as e:
            logger.info(f"Client disconnected: {client_address} (code={e.code}, reason='{e.reason}')")
        except Exception as e:
            logger.error(f"Unexpected error in client session {client_address}: {e}", exc_info=True)
        finally:
            self.clients.discard(websocket)
            logger.info(f"Client cleanup finished for {client_address} (Remaining: {len(self.clients)})")

    async def _poll_pending_commands_loop(self):
        """
        Periodically checks if Soar generated output-link commands (e.g., when the user
        steps the agent manually inside SoarJavaDebugger) and dispatches them to RPG Maker.
        """
        while True:
            await asyncio.sleep(0.15)
            if not self.clients or not self.sml_manager._is_initialized:
                continue
            try:
                commands = self.sml_manager.get_pending_commands()
                for cmd in commands:
                    logger.info(f"Dispatching Soar output command (from debugger/step) to clients: {cmd}")
                    cmd_envelope = self._create_envelope("agent_command", cmd)
                    for client in list(self.clients):
                        try:
                            await client.send(cmd_envelope)
                        except Exception as e:
                            logger.warning(f"Failed to send command to client: {e}")
            except Exception as e:
                logger.debug(f"Error polling pending commands: {e}")

    async def start(self):
        logger.info("Initializing Soar Cognitive Architecture...")
        self.sml_manager.initialize()

        logger.info(f"Starting Soar WebSocket bridge on ws://{self.host}:{self.port}...")
        async with websockets.serve(self.client_handler, self.host, self.port):
            logger.info(f"=== Soar Bridge Pipe Listening on ws://{self.host}:{self.port} ===")
            logger.info("Ready to receive perception grid updates (radius 2 / 5x5) from RPG Maker.")
            poll_task = asyncio.create_task(self._poll_pending_commands_loop())
            try:
                await asyncio.Future()
            finally:
                poll_task.cancel()

def parse_args():
    parser = argparse.ArgumentParser(description="Soar-RPG Maker WebSocket Bridge Server")
    parser.add_argument(
        "positional_file",
        nargs="?",
        default=None,
        help="Path or filename of the Soar production file (.soar) to load on startup (optional positional argument)"
    )
    parser.add_argument(
        "--soar-file", "-f",
        dest="agent_file",
        default=None,
        help="Path or filename of the Soar production file (.soar) to load on startup"
    )
    parser.add_argument(
        "--debugger", "-d",
        action="store_true",
        help="Automatically spawn SoarJavaDebugger connected to the running Soar kernel"
    )
    parser.add_argument(
        "--manual-step", "-m",
        action="store_true",
        help="Do not auto-step Soar on grid updates; let SoarJavaDebugger step/run the agent manually"
    )
    parser.add_argument(
        "--host",
        default=BRIDGE_HOST,
        help=f"WebSocket host address (default: {BRIDGE_HOST})"
    )
    parser.add_argument(
        "--port", "-p",
        type=int,
        default=BRIDGE_PORT,
        help=f"WebSocket port (default: {BRIDGE_PORT})"
    )
    return parser.parse_args()

def main():
    args = parse_args()
    chosen_file = args.agent_file or args.positional_file or DEFAULT_SOAR_AGENT_FILE
    server = SoarBridgeServer(
        host=args.host,
        port=args.port,
        agent_file=chosen_file,
        spawn_debugger=args.debugger,
        manual_step=args.manual_step
    )
    try:
        asyncio.run(server.start())
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Received termination signal.")
    finally:
        server.sml_manager.shutdown()

if __name__ == "__main__":
    main()
