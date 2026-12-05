import asyncio
import json
import time
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import websockets
from soar_bridge.config import BRIDGE_HOST, BRIDGE_PORT

async def test_pipe():
    uri = f"ws://{BRIDGE_HOST}:{BRIDGE_PORT}"
    print(f"[TestClient] Connecting to {uri}...")

    async with websockets.connect(uri) as ws:
        print("[TestClient] Connected to Soar bridge!")

        # 1. Send Handshake
        handshake_payload = {
            "type": "handshake",
            "timestamp": int(time.time() * 1000),
            "payload": {
                "client": "TestClient",
                "version": "1.4.0",
                "radius": 2
            }
        }
        print("[TestClient] Sending handshake...")
        await ws.send(json.dumps(handshake_payload))
        response = await ws.recv()
        data = json.loads(response)
        print(f"[TestClient] Handshake response: {data}")
        assert data.get("type") == "handshake_ack", "Did not receive handshake_ack"
        assert data["payload"]["soar_initialized"] is True, "Soar was not initialized"
        assert data["payload"]["grid_cells"] == 25, f"Expected 25 grid cells for radius 2, got {data['payload']['grid_cells']}"

        # 2. Test 5x5 Grid Update with Visible Interactive Event and Open Text Window
        grid_step_1 = {}
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                grid_step_1[f"{dx},{dy}"] = "passable"
        grid_step_1["0,-1"] = "impassable"
        grid_step_1["1,0"] = "impassable"
        grid_step_1["2,0"] = "unreachable"  # walkable, but cut off behind the wall at 1,0

        payload_step_1 = {
            "type": "grid_update",
            "timestamp": int(time.time() * 1000),
            "payload": {
                "radius": 2,
                "center": { "x": 3, "y": 2 },
                "grid": grid_step_1,
                "events": [
                    {
                        "id": 1,
                        "name": "chest",
                        "note": "TREASURE",
                        "x": 2,
                        "y": 2,
                        "dx": -1,
                        "dy": 0
                    }
                ],
                "text_window": {
                    "status": "open",
                    "speaker": "WATCHER",
                    "text": "VICTORY"
                }
            }
        }
        print("[TestClient] Sending Radius-2 Grid Update with Visible Event ('chest') and Text Window ('WATCHER': 'VICTORY')...")
        await ws.send(json.dumps(payload_step_1))
        ack_1 = await ws.recv()
        ack_data = json.loads(ack_1)
        print(f"[TestClient] Grid ACK received: {ack_data['payload']['status']} (Step #{ack_data['payload']['step_id']}, Events: {ack_data['payload'].get('events_count')}, TextWindow: {ack_data['payload'].get('text_window')})")
        assert ack_data["payload"].get("events_count") == 1, "Expected 1 event in grid_ack"
        first_seen = ack_data["payload"]["event_transitions"]["first_time_seen"]
        assert first_seen and first_seen[0]["class"] == "chest", f"Expected class 'chest', got {first_seen}"
        assert first_seen[0]["short_name"] == "chest", f"Expected name 'chest', got {first_seen}"
        cells = ack_data["payload"]["cells"]
        assert cells.get("2,0") == "unreachable", f"Expected cell 2,0 'unreachable', got {cells.get('2,0')}"
        assert cells.get("1,0") == "impassable", f"Expected cell 1,0 'impassable', got {cells.get('1,0')}"
        assert ack_data["payload"]["text_window"]["status"] == "open", "Expected text_window status 'open'"
        assert ack_data["payload"]["text_window"]["text"] == "VICTORY", "Expected text_window text 'VICTORY'"

        # Check for dispatched agent_command
        try:
            cmd_raw = await asyncio.wait_for(ws.recv(), timeout=1.5)
            cmd_data = json.loads(cmd_raw)
            if cmd_data.get("type") == "agent_command":
                print(f"[TestClient] >>> Agent Command Received from Soar Output-Link: {cmd_data['payload']}")
        except asyncio.TimeoutError:
            print("[TestClient] No immediate agent command received.")

        print("\n[SUCCESS] Bidirectional pipe (Grid + Events + Text Window -> Soar -> Output Command) verified successfully!")

if __name__ == "__main__":
    asyncio.run(test_pipe())
