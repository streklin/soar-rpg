import asyncio
import json
import logging
import time
import sys
import argparse
import csv
from typing import Optional
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import websockets
from soar_bridge.config import (
    PROJECT_ROOT,
    BRIDGE_HOST,
    BRIDGE_PORT,
    DEFAULT_AGENT_NAME,
    DEFAULT_SOAR_AGENT_FILE,
    BRIDGE_LOGS_DIR,
    NARRATIVE_LOGS_DIR,
    DEFAULT_BRIDGE_LOG_FILE,
    ENABLE_LOG_NARRATION
)
from soar_bridge.sml_manager import SoarSMLManager
from soar_bridge.soar_narrate_llm import SoarNarrateLLM
from soar_bridge.log_narrate_llm import LogNarrateLLM

def setup_logging(log_file: Optional[str] = DEFAULT_BRIDGE_LOG_FILE) -> None:
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_path, encoding="utf-8"))

    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s.%(msecs)03d] [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True
    )

setup_logging()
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
        manual_step: bool = False,
        exit_after_narration: bool = True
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
        self.narrate_llm: Optional[SoarNarrateLLM] = None
        self.log_narrate_llm: Optional[LogNarrateLLM] = None
        self.clients = set()
        # Set once the agent sends its first ^narrate: the game is over (the chest was opened) and the
        # bridge runs the agent itself until the narration is finished (see _poll_pending_commands_loop).
        self.narrating = False
        self.exit_after_narration = exit_after_narration
        # Set once the final narrative and the log narration are saved; start() then returns.
        self.narration_finished: Optional[asyncio.Event] = None
        # Output commands are handled one batch at a time, so narrate segments reach the LLM in order
        # even when the poll loop and a grid update both have commands to process.
        self.command_lock: Optional[asyncio.Lock] = None

    def _get_narrate_llm(self) -> SoarNarrateLLM:
        if self.narrate_llm is None:
            logger.info("Initializing SoarNarrateLLM agent...")
            self.narrate_llm = SoarNarrateLLM()
        return self.narrate_llm

    def _get_log_narrate_llm(self) -> LogNarrateLLM:
        if self.log_narrate_llm is None:
            logger.info("Initializing LogNarrateLLM agent...")
            self.log_narrate_llm = LogNarrateLLM()
        return self.log_narrate_llm

    @staticmethod
    def _current_log_file() -> Optional[Path]:
        """
        The bridge log this run is writing to; falls back to the newest log in BRIDGE_LOGS_DIR.
        """
        for handler in logging.getLogger().handlers:
            if isinstance(handler, logging.FileHandler):
                handler.flush()
                return Path(handler.baseFilename)
        return LogNarrateLLM.find_latest_log(BRIDGE_LOGS_DIR)

    def _write_token_usage_report(self, timestamp: str) -> None:
        """
        Writes the token usage of this run's narration LLMs to
        logs/narrative/token_usage_TIMESTAMP.json (totals plus every call) and appends one
        summary row per LLM to logs/narrative/token_usage_summary.csv for analysis.
        """
        try:
            trackers = [llm.usage for llm in (self.narrate_llm, self.log_narrate_llm) if llm is not None]
            if not trackers:
                return
            log_file = self._current_log_file()
            report = {
                "timestamp": timestamp,
                "bridge_log": log_file.name if log_file else None,
                "llms": [t.report() for t in trackers],
            }
            NARRATIVE_LOGS_DIR.mkdir(parents=True, exist_ok=True)
            report_file = NARRATIVE_LOGS_DIR / f"token_usage_{timestamp}.json"
            report_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

            summary_file = NARRATIVE_LOGS_DIR / "token_usage_summary.csv"
            fields = ["timestamp", "bridge_log", "llm", "model", "calls", "input_tokens",
                      "output_tokens", "total_tokens", "reasoning_tokens", "cache_read_tokens",
                      "cache_write_tokens", "seconds"]
            new_file = not summary_file.exists()
            if not new_file:
                # Rows written before a column was added: rewrite the file with the current
                # columns (missing values left empty) so new rows line up with the header.
                with summary_file.open(newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    old_rows, old_fields = list(reader), reader.fieldnames
                if old_fields != fields:
                    with summary_file.open("w", newline="", encoding="utf-8") as f:
                        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
                        writer.writeheader()
                        writer.writerows(old_rows)
            with summary_file.open("a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                if new_file:
                    writer.writeheader()
                for t in trackers:
                    writer.writerow({"timestamp": timestamp, "bridge_log": report["bridge_log"],
                                     "llm": t.name, "model": t.model, **t.totals()})

            logger.info(f"[IMPORTANT] [OUTPUT] [NARRATIVE] Token usage report saved to '{report_file}'")

            # The two final datapoints: total input/output tokens of each narration LLM.
            def total_line(label: str, llm) -> str:
                if llm is None:
                    return f"  {label:<9} not run"
                t = llm.usage.totals()
                return (f"  {label:<9} input={t['input_tokens']:,}  output={t['output_tokens']:,}  "
                        f"total={t['total_tokens']:,}  (input includes cache read={t['cache_read_tokens']:,}, "
                        f"cache write={t['cache_write_tokens']:,}; {t['calls']} calls, {llm.usage.model})")
            logger.info(
                "[IMPORTANT] [OUTPUT] [NARRATIVE] TOTAL TOKENS USED\n"
                + total_line("soar_llm", self.narrate_llm) + "\n"
                + total_line("log_llm", self.log_narrate_llm)
            )
        except Exception as e:
            logger.error(f"Error writing the token usage report: {e}", exc_info=True)

    async def _narrate_latest_log(self, timestamp: str) -> None:
        """
        Narrates the most recent bridge log with LogNarrateLLM and saves it next to the
        Soar-generated narrative as log_narrative_TIMESTAMP.txt.
        Does nothing when ENABLE_LOG_NARRATION is off (see config.py).
        """
        if not ENABLE_LOG_NARRATION:
            logger.info("[OUTPUT] [NARRATIVE] Log narration is disabled (ENABLE_LOG_NARRATION = False); skipping.")
            return
        log_file = self._current_log_file()
        if log_file is None or not log_file.is_file():
            logger.warning("[OUTPUT] [NARRATIVE] No bridge log found; skipping log narration.")
            return

        logger.info(f"[OUTPUT] [NARRATIVE] Generating log narration from '{log_file}'...")
        try:
            llm = self._get_log_narrate_llm()
            log_narrative = await asyncio.to_thread(llm.generate, log_file)
            log_narrative_file = NARRATIVE_LOGS_DIR / f"log_narrative_{timestamp}.txt"
            log_narrative_file.write_text(log_narrative + "\n", encoding="utf-8")
            logger.info(
                f"[IMPORTANT] [OUTPUT] [NARRATIVE] Log narration saved to '{log_narrative_file}':\n"
                f"{log_narrative}"
            )
        except Exception as e:
            logger.error(f"Error generating log narration from '{log_file}': {e}", exc_info=True)

    async def _handle_output_commands(self, commands: list, target_websocket=None) -> None:
        """
        Routes output-link commands generated by Soar:
        - 'narrate': passes serialized WMEs to SoarNarrateLLM.produce_next_segment()
        - 'close-narration': runs SoarNarrateLLM.build_narrative() and writes narrative_TIMESTAMP.txt
        - All other commands (move, move-to, locate, interact, advance-text): dispatches to RPG Maker client(s)
        """
        async with self.command_lock:
            await self._handle_output_commands_locked(commands, target_websocket)

    async def _handle_output_commands_locked(self, commands: list, target_websocket=None) -> None:
        for cmd in commands:
            cmd_name = str(cmd.get("command", "")).lower()

            if cmd_name == "narrate":
                if str(cmd.get("status", "")).lower() == "complete":
                    continue
                if not self.narrating:
                    self.narrating = True
                    logger.info(
                        "[IMPORTANT] [NARRATIVE] Narration started; the bridge now runs the agent itself "
                        "until the narrative is finished, and ignores further perception updates."
                    )
                wme_str = cmd.get("wme_string", "")
                logger.info(
                    f"[OUTPUT] [NARRATIVE] Step #{self.sml_manager.step_counter} | "
                    f"Passing WMEs in 'narrate' to SoarNarrateLLM.produce_next_segment: {wme_str}"
                )
                try:
                    llm = self._get_narrate_llm()
                    segment_text = await asyncio.to_thread(llm.produce_next_segment, wme_str)
                    logger.info(f"[OUTPUT] [NARRATIVE] Generated segment: {segment_text}")
                except Exception as e:
                    logger.error(f"Error in SoarNarrateLLM.produce_next_segment for '{wme_str}': {e}", exc_info=True)

            elif cmd_name in ("close-narration", "close_narration"):
                if str(cmd.get("status", "")).lower() == "complete":
                    continue
                logger.info(
                    f"[IMPORTANT] [OUTPUT] [NARRATIVE] Step #{self.sml_manager.step_counter} | "
                    f"Received 'close-narration' command. Building final narrative..."
                )
                try:
                    llm = self._get_narrate_llm()
                    final_narrative = await asyncio.to_thread(llm.build_narrative)
                    timestamp = time.strftime("%Y%m%d_%H%M%S")
                    NARRATIVE_LOGS_DIR.mkdir(parents=True, exist_ok=True)
                    narrative_file = NARRATIVE_LOGS_DIR / f"narrative_{timestamp}.txt"
                    narrative_file.write_text(final_narrative + "\n", encoding="utf-8")
                    logger.info(
                        f"[IMPORTANT] [OUTPUT] [NARRATIVE] Final narrative saved to '{narrative_file}':\n"
                        f"{final_narrative}"
                    )
                except Exception as e:
                    logger.error(f"Error building or saving final narrative on 'close-narration': {e}", exc_info=True)
                else:
                    await self._narrate_latest_log(timestamp)
                    self._write_token_usage_report(timestamp)
                if self.exit_after_narration and self.narration_finished is not None:
                    logger.info("[IMPORTANT] [NARRATIVE] Explanation complete; shutting down the bridge.")
                    self.narration_finished.set()

            else:
                logger.info(f"[OUTPUT] Step #{self.sml_manager.step_counter} | Dispatching Soar command to RPG Maker: {cmd}")
                cmd_envelope = self._create_envelope("agent_command", cmd)
                if target_websocket is not None:
                    await target_websocket.send(cmd_envelope)
                else:
                    for client in list(self.clients):
                        try:
                            await client.send(cmd_envelope)
                        except Exception as e:
                            logger.warning(f"Failed to send command to client: {e}")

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

        elif msg_type == "grid_update" and self.narrating:
            # The game is over and the agent is explaining itself; perception no longer matters.
            await websocket.send(self._create_envelope("grid_ack", {"status": "ignored_narrating"}))

        elif msg_type == "grid_update":
            grid_data = payload.get("grid", {})
            center_info = payload.get("center", {})
            events_data = payload.get("events", [])
            text_window_data = payload.get("text_window", None)
            is_moving_data = payload.get("is_moving", False)
            health_data = payload.get("health", None)
            game_over = payload.get("game_over", False) is True
            if game_over:
                logger.info(
                    "[IMPORTANT] [INPUT] Game Over reported by RPG Maker; no more perception updates will "
                    "follow, so the bridge now runs the agent itself until it has explained what it did."
                )
            try:
                updated_cells = self.sml_manager.update_grid(
                    grid_data,
                    center_dict=center_info,
                    events_list=events_data,
                    text_window_dict=text_window_data,
                    is_moving=is_moving_data,
                    health_dict=health_data,
                    game_over=game_over
                )
                if game_over:
                    self.narrating = True
                if self.sml_manager.output_capture_enabled:
                    # Commands from this update's run were captured by the output callback.
                    commands = self.sml_manager.drain_captured_commands()
                else:
                    commands = self.sml_manager.get_pending_commands()
                transitions = self.sml_manager.last_event_transitions
                first_time_seen = transitions.get("first_time_seen", [])
                lost_sight = transitions.get("lost_sight", [])
                is_important = bool(first_time_seen or lost_sight)

                response = self._create_envelope("grid_ack", {
                    "status": "updated",
                    "step_id": self.sml_manager.step_counter,
                    "center": center_info,
                    "is_moving": self.sml_manager.current_is_moving,
                    "cells": updated_cells,
                    "events_count": len(self.sml_manager.current_events),
                    "important": is_important,
                    "event_transitions": transitions,
                    "text_window": self.sml_manager.current_text_window,
                    "commands": commands
                })
                await websocket.send(response)

                # Log Input Action with [IMPORTANT] tag if seeing an event for the first time or losing sight of a previously seen event
                important_prefix = "[IMPORTANT] " if is_important else ""
                visible_names = [
                    f"{e['class']}:'{e['name']}'@({e['x']},{e['y']})"
                    + ("[unreachable]" if e.get("reachable") == "false" else "")
                    for e in self.sml_manager.current_events
                ]
                tw_state = self.sml_manager.current_text_window
                tw_summary = f"open('{tw_state['speaker']}': '{tw_state['text']}')" if tw_state["status"] == "open" else "closed"

                logger.info(
                    f"{important_prefix}[INPUT] Step #{self.sml_manager.step_counter} | "
                    # Same clock as the Soar narrative's ^start / ^end (epmem stores one episode per
                    # decision cycle), so both narrations can judge durations the same way.
                    f"dc={self.sml_manager.decision_cycle} | "
                    f"pos=({center_info.get('x')},{center_info.get('y')}) | "
                    f"is_moving={self.sml_manager.current_is_moving} | "
                    + (f"hp={self.sml_manager.current_health['hp']}/{self.sml_manager.current_health['max_hp']} | "
                       if self.sml_manager.current_health else "") +
                    f"visible_events={visible_names} | "
                    f"text_window={tw_summary}"
                )

                for ev in first_time_seen:
                    logger.info(
                        f"[IMPORTANT] [INPUT] Event seen for the FIRST TIME: "
                        f"'{ev['name']}' (class={ev['class']}, id={ev['id']}, note='{ev['note']}') at ({ev['x']}, {ev['y']})"
                    )
                for ev in lost_sight:
                    logger.info(
                        f"[IMPORTANT] [INPUT] Lost sight of previously visible event: "
                        f"'{ev['name']}' (class={ev['class']}, id={ev['id']}) last seen at ({ev['x']}, {ev['y']})"
                    )

                # Process any Soar output-link commands (narrate, close-narration, or RPG Maker actions)
                await self._handle_output_commands(commands, target_websocket=websocket)
            except Exception as e:
                logger.error(f"Error applying grid update: {e}", exc_info=True)
                await websocket.send(self._create_envelope("error", {"message": str(e)}))

        elif msg_type in ("send_command", "agent_command"):
            logger.info(f"[OUTPUT] Forwarding external command to connected clients: {payload}")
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
        steps the agent manually inside SoarJavaDebugger) and processes them (invoking
        SoarNarrateLLM for 'narrate'/'close-narration' or dispatching actions to RPG Maker).
        """
        while True:
            await asyncio.sleep(0.15)
            if not self.sml_manager._is_initialized:
                continue
            try:
                if self.narrating and not self.sml_manager.manual_step:
                    # No perception updates drive the agent any more (opening the chest ends the
                    # game), so run it here until it produces its next narrate / close-narration.
                    self.sml_manager.run_until_output()
                if self.sml_manager.output_capture_enabled:
                    # Debugger mode: commands were already collected inside the kernel's output
                    # callback; reading them here makes no SML calls, so it can't collide with a
                    # debugger-driven run.
                    commands = self.sml_manager.drain_captured_commands()
                else:
                    commands = self.sml_manager.get_pending_commands()
                if commands:
                    await self._handle_output_commands(commands, target_websocket=None)
            except Exception as e:
                # WARNING, not DEBUG: a silent failure here leaves a command (e.g. ^narrate) unhandled
                # and the agent waiting on it forever, with nothing in the log to show why.
                logger.warning(f"Error polling pending commands: {e}", exc_info=True)

    async def start(self):
        logger.info("Initializing Soar Cognitive Architecture...")
        self.narration_finished = asyncio.Event()
        self.command_lock = asyncio.Lock()
        self.sml_manager.initialize()
        if self.sml_manager.spawn_debugger or self.sml_manager.manual_step:
            # The debugger can run the agent at any moment, so don't touch the output-link from
            # this thread; collect commands in the kernel's after-output callback instead.
            self.sml_manager.enable_output_capture()

        logger.info(f"Starting Soar WebSocket bridge on ws://{self.host}:{self.port}...")
        async with websockets.serve(self.client_handler, self.host, self.port):
            logger.info(f"=== Soar Bridge Pipe Listening on ws://{self.host}:{self.port} ===")
            logger.info("Ready to receive perception grid updates (radius 2 / 5x5) from RPG Maker.")
            poll_task = asyncio.create_task(self._poll_pending_commands_loop())
            try:
                await self.narration_finished.wait()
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
        "--keep-running", "-k",
        action="store_true",
        help="Keep the bridge running after the final narrative is saved (default: exit)"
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
    parser.add_argument(
        "--log-file", "-l",
        default=DEFAULT_BRIDGE_LOG_FILE,
        help=f"Path to bridge log file (default: {DEFAULT_BRIDGE_LOG_FILE})"
    )
    return parser.parse_args()

def main():
    args = parse_args()
    if args.log_file != DEFAULT_BRIDGE_LOG_FILE:
        setup_logging(args.log_file)
    chosen_file = args.agent_file or args.positional_file or DEFAULT_SOAR_AGENT_FILE
    server = SoarBridgeServer(
        host=args.host,
        port=args.port,
        agent_file=chosen_file,
        spawn_debugger=args.debugger,
        manual_step=args.manual_step,
        exit_after_narration=not args.keep_running
    )
    try:
        asyncio.run(server.start())
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Received termination signal.")
    finally:
        server.sml_manager.shutdown()

if __name__ == "__main__":
    main()
