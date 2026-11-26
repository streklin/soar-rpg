import re
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
from langchain.agents import create_agent

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# A new log record starts with "[YYYY-MM-DD HH:MM:SS.mmm]"; anything else is a continuation line.
LOG_LINE_START = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}\]")


class LogNarrateLLM():

    def __init__(self) -> None:
        self.system_prompt = """
        You convert agent log files into short natural-language descriptions.

        Context:
            - The agent's overall task was to find all treasure chests and open them.
            - The log file will have a description of all data that passes between Soar and RPGMaker
          
        Instructions:    
            - Answer as the agent responding to the question "What did you do?"
            - Write in the first person and the past tense, in one or two sentences per action
            - Try not to repeat grouped actions - summarize similar activities that happen together.
            - State how long each activity took as a duration in decision cycles (end minus start). Do not mention the start or end cycle numbers.
            - Describe only what the segment and earlier segments support. Do not invent details, motives, or outcomes.

        
        Examples:
            Input:
                [2026-11-21 12:47:07.769] [INFO] [SoarBridgeServer] [INPUT] Step #1 | pos=(13,7) | is_moving=false | visible_events=[] | text_window=closed
                [2026-11-21 12:47:08.006] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M2 ^x 12 ^y 5)', 'y': 5, 'x': 12}
                [2026-11-21 12:47:08.006] [INFO] [SoarBridgeServer] [INPUT] Step #2 | pos=(13,7) | is_moving=false | visible_events=[] | text_window=closed
                [2026-11-21 12:47:08.006] [INFO] [SoarBridgeServer] [OUTPUT] Step #2 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M2 ^x 12 ^y 5)', 'y': 5, 'x': 12}
                [2026-11-21 12:47:08.007] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M2 ^x 12 ^y 5)', 'y': 5, 'x': 12, 'status': 'complete'}
                [2026-11-21 12:47:08.007] [INFO] [SoarBridgeServer] [OUTPUT] Step #2 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M2 ^x 12 ^y 5)', 'y': 5, 'x': 12, 'status': 'complete'}
                [2026-11-21 12:47:08.351] [INFO] [SoarBridgeServer] [INPUT] Step #3 | pos=(13,6) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:08.680] [INFO] [SoarBridgeServer] [INPUT] Step #4 | pos=(13,5) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.006] [INFO] [SoarBridgeServer] [INPUT] Step #5 | pos=(12,5) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.132] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M3 ^x 10 ^y 7)', 'y': 7, 'x': 10}
                [2026-11-21 12:47:09.132] [INFO] [SoarBridgeServer] [INPUT] Step #6 | pos=(12,5) | is_moving=false | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.132] [INFO] [SoarBridgeServer] [OUTPUT] Step #6 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M3 ^x 10 ^y 7)', 'y': 7, 'x': 10}
                [2026-11-21 12:47:09.474] [INFO] [SoarBridgeServer] [INPUT] Step #7 | pos=(11,5) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.804] [INFO] [SoarBridgeServer] [INPUT] Step #8 | pos=(11,6) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:10.145] [INFO] [SoarBridgeServer] [INPUT] Step #9 | pos=(11,7) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:10.472] [INFO] [SoarBridgeServer] [INPUT] Step #10 | pos=(10,7) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:10.596] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M4 ^x 13 ^y 8)', 'y': 8, 'x': 13}
                [2026-11-21 12:47:10.597] [INFO] [SoarBridgeServer] [INPUT] Step #11 | pos=(10,7) | is_moving=false | visible_events=[] | text_window=closed
                [2026-11-21 12:47:10.597] [INFO] [SoarBridgeServer] [OUTPUT] Step #11 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M4 ^x 13 ^y 8)', 'y': 8, 'x': 13}
                [2026-11-21 12:47:10.597] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M4 ^x 13 ^y 8)', 'y': 8, 'x': 13, 'status': 'complete'}
                [2026-11-21 12:47:10.597] [INFO] [SoarBridgeServer] [OUTPUT] Step #11 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M4 ^x 13 ^y 8)', 'y': 8, 'x': 13, 'status': 'complete'}
            Output: 
                I searched for the treasure chest for 11 cycles.

            Input: 
                1] [INFO] [SoarBridgeServer] [IMPORTANT] [INPUT] Step #124 | pos=(4,2) | is_moving=true | visible_events=["'GOAL A'@(2,2)"] | text_window=closed
                [2026-11-21 12:47:43.201] [INFO] [SoarBridgeServer] [IMPORTANT] [INPUT] Event seen for the FIRST TIME: 'GOAL A' (id=1, note='TREASURE') at (2, 2)
                [2026-11-21 12:47:43.546] [INFO] [SoarBridgeServer] [INPUT] Step #125 | pos=(3,2) | is_moving=true | visible_events=["'GOAL A'@(2,2)"] | text_window=closed
                [2026-11-21 12:47:43.687] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M23 ^x 2 ^y 2)', 'y': 2, 'x': 2}
                [2026-11-21 12:47:43.687] [INFO] [SoarBridgeServer] [INPUT] Step #126 | pos=(3,2) | is_moving=false | visible_events=["'GOAL A'@(2,2)"] | text_window=closed
                [2026-11-21 12:47:43.687] [INFO] [SoarBridgeServer] [OUTPUT] Step #126 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M23 ^x 2 ^y 2)', 'y': 2, 'x': 2}
                [2026-11-21 12:47:43.687] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M23 ^x 2 ^y 2)', 'y': 2, 'x': 2, 'status': 'complete'}
                [2026-11-21 12:47:43.688] [INFO] [SoarBridgeServer] [OUTPUT] Step #126 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M23 ^x 2 ^y 2)', 'y': 2, 'x': 2, 'status': 'complete'}
                [2026-11-21 12:47:44.014] [INFO] [SoarBridgeServer] [INPUT] Step #127 | pos=(3,2) | is_moving=true | visible_events=["'GOAL A'@(2,2)"] | text_window=closed
                [2026-11-21 12:47:44.154] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M24 ^x 2 ^y 2)', 'y': 2, 'x': 2}
                [2026-11-21 12:47:44.155] [INFO] [SoarBridgeServer] [INPUT] Step #128 | pos=(3,2) | is_moving=false | visible_events=["'GOAL A'@(2,2)"] | text_window=open('WATCHER': 'VICTORY')

            Output: 
                I saw the treasure chest, so I spent the next 4 cycles moving towards it and opening it.
        """

        self.agent = create_agent(
            model="claude-sonnet-4-6",
            system_prompt=self.system_prompt
        )

    @staticmethod
    def find_latest_log(log_dir: Path) -> Optional[Path]:
        """
        Returns the most recently modified *.log file in log_dir, or None if there are none.
        """
        logs = [p for p in Path(log_dir).glob("*.log") if p.is_file()]
        return max(logs, key=lambda p: p.stat().st_mtime) if logs else None

    @staticmethod
    def _load_log(log_file: Path) -> str:
        """
        Reads the log and drops the [NARRATIVE] lines (and their multi-line continuations),
        so the LLM narrates from the raw Soar <-> RPG Maker traffic rather than copying
        the segment narrative that SoarNarrateLLM already produced.
        """
        kept = []
        skipping = False
        for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if LOG_LINE_START.match(line):
                skipping = "[NARRATIVE]" in line
            if not skipping:
                kept.append(line)
        return "\n".join(kept).strip()

    def generate(self, log_file: str | Path) -> str:
        """
        Generates the narrative from the log file.
        """
        log_path = Path(log_file)
        log_text = self._load_log(log_path)
        if not log_text:
            raise ValueError(f"Log file '{log_path}' is empty after filtering.")

        prompt = f"Here is the agent's log. What did you do?\n\n{log_text}"

        result = self.agent.invoke(
            {"messages": [{"role": "user", "content": prompt}]}
        )

        return self._extract_text(result["messages"][-1])

    @staticmethod
    def _extract_text(message) -> str:
        """
        Pulls the plain text out of the agent's final message.
        """
        blocks = getattr(message, "content_blocks", None)
        if isinstance(blocks, list) and blocks:
            parts = []
            for b in blocks:
                if isinstance(b, dict):
                    if "text" in b:
                        parts.append(str(b["text"]))
                elif isinstance(b, str):
                    parts.append(b)
            return " ".join(parts).strip()
        content = getattr(message, "content", None)
        if isinstance(content, str):
            return content.strip()
        return str(message).strip()
