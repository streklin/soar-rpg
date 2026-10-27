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
    or the soar_agents/ folder.
    """
    if not file_path:
        return None
    p = Path(file_path)
    if p.is_file():
        return str(p.resolve())
    project_root = Path(__file__).resolve().parent.parent
    candidate = project_root / file_path
    if candidate.is_file():
        return str(candidate.resolve())
    candidate = project_root / "soar_agents" / file_path
    if candidate.is_file():
        return str(candidate.resolve())
    return str(p.resolve())

class SoarBridgeServer:
    def __init__(self, host: str = BRIDGE_HOST, port: int = BRIDGE_PORT, agent_file: Optional[str] = None):
        self.host = host
        self.port = port
        resolved_file = resolve_soar_file(agent_file) if agent_file else DEFAULT_SOAR_AGENT_FILE
        self.sml_manager = SoarSMLManager(agent_name=DEFAULT_AGENT_NAME, agent_file=resolved_file)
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
            try:
                updated_cells = self.sml_manager.update_grid(grid_data, center_dict=center_info)
                commands = self.sml_manager.get_pending_commands()
                response = self._create_envelope("grid_ack", {
                    "status": "updated",
                    "step_id": self.sml_manager.step_counter,
                    "center": center_info,
                    "cells": updated_cells,
                    "commands": commands
                })
                await websocket.send(response)
                logger.info(f"Grid update processed for center {center_info} (Step #{self.sml_manager.step_counter}, {len(updated_cells)} cells)")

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

    async def start(self):
        logger.info("Initializing Soar Cognitive Architecture...")
        self.sml_manager.initialize()

        logger.info(f"Starting Soar WebSocket bridge on ws://{self.host}:{self.port}...")
        async with websockets.serve(self.client_handler, self.host, self.port):
            logger.info(f"=== Soar Bridge Pipe Listening on ws://{self.host}:{self.port} ===")
            logger.info("Ready to receive perception grid updates (radius 2 / 5x5) from RPG Maker.")
            await asyncio.Future()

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
    server = SoarBridgeServer(host=args.host, port=args.port, agent_file=chosen_file)
    try:
        asyncio.run(server.start())
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Received termination signal.")
    finally:
        server.sml_manager.shutdown()

if __name__ == "__main__":
    main()
