import re
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_ollama import ChatOllama
import time
from soar_bridge.token_usage import TokenUsageTracker

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# A new log record starts with "[YYYY-MM-DD HH:MM:SS.mmm]"; anything else is a continuation line.
LOG_LINE_START = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}\]")


class LogNarrateLLM():

    def __init__(self) -> None:
        self.system_prompt = """
        You convert an agent's log file into a short natural-language account of what it did.

        Context:
            - The agent explored a map looking for treasure chests to open. Closed doors can block the way.
              Each door is opened by the switch with the same name (switch A opens door A). Monsters can also
              block the way; fighting one costs 25-50 health, and reaching 0 health means losing. Potions fully
              restore health. The agent opens a chest, presses a switch, fights a monster, or drinks a potion by
              walking into it, which removes that object from the map.
            - Input lines include hp=<current>/<max> when the game reports health. A drop in hp after walking into
              a monster is the damage from that fight; a rise after walking into a potion is the potion's effect.
            - The log records all data passing between the Soar agent and RPG Maker. The useful lines are:
                [INPUT] Step #N | dc=D | pos=(x,y) | is_moving=... | hp=... | visible_events=[...] | text_window=...
                    One perception update. dc is the agent's clock (its decision-cycle count) at that update;
                    use it, not the Step number, to judge how long things took. visible_events lists objects in
                    view as class:'name'@(x,y), e.g. chest:'chest'@(4,6), door:'door A'@(8,6),
                    switch:'switch A'@(12,4); [unreachable] after an entry means it was in view but cut off
                    (e.g. seen through a closed door).
                [INPUT] Event seen for the FIRST TIME / Lost sight of previously visible event
                    An object coming into or going out of view.
                [OUTPUT] ... {'command': 'move-to', ... 'x': X, 'y': Y}
                    The agent deciding to walk to (X, Y). Lines with 'status': 'complete' repeat an
                    earlier command and are not new decisions.
            - There is only one treasure chest, and opening it is the agent's goal: it ends the game. A line
              saying "Game Over reported by RPG Maker" while the agent is next to the chest (with hp above 0)
              means it opened the chest and achieved its goal; with hp at 0 it means the agent was defeated.
              End the account by saying whether the goal was achieved.
            - An object the agent walked into that then disappears from visible_events while the agent is
              still next to it was opened or pressed. An object that disappears because the agent walked
              away was only lost from view.

        Instructions:
            - Answer as the agent responding to the question "What did you do?"
            - Write in the first person and the past tense, in one or two sentences per activity.
            - Group consecutive similar actions (e.g. many moves while exploring) into one activity.
            - Describe only what the log supports. Do not invent details, motives, or outcomes.
            - Do not mention step numbers, dc values, coordinates, or timestamps.

        Timing rule:
            - For each activity, work out the dc of its last line minus the dc of its first line. If it is more
              than 200, say the activity took a long time (e.g. "for a long time", "it took me a long time to...").
            - Otherwise, say nothing at all about how long it took: no durations and no words like "quickly",
              "briefly", or "soon".
            - Never mention numbers of steps, cycles, or decision cycles, or the dc values themselves.

        Examples:
            Input:
                [2026-11-21 12:47:07.769] [INFO] [SoarBridgeServer] [INPUT] Step #1 | dc=2 | pos=(13,7) | is_moving=false | visible_events=[] | text_window=closed
                [2026-11-21 12:47:08.006] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M2 ^x 12 ^y 5)', 'y': 5, 'x': 12}
                [2026-11-21 12:47:08.006] [INFO] [SoarBridgeServer] [INPUT] Step #2 | dc=3 | pos=(13,7) | is_moving=false | visible_events=[] | text_window=closed
                [2026-11-21 12:47:08.006] [INFO] [SoarBridgeServer] [OUTPUT] Step #2 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M2 ^x 12 ^y 5)', 'y': 5, 'x': 12}
                [2026-11-21 12:47:08.351] [INFO] [SoarBridgeServer] [INPUT] Step #3 | dc=5 | pos=(13,6) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:08.680] [INFO] [SoarBridgeServer] [INPUT] Step #4 | dc=6 | pos=(13,5) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.006] [INFO] [SoarBridgeServer] [INPUT] Step #5 | dc=7 | pos=(12,5) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.132] [INFO] [SoarSMLManager] [OUTPUT] Retrieved Soar output-link command: {'command': 'move-to', 'wme_string': '(M3 ^x 10 ^y 7)', 'y': 7, 'x': 10}
                [2026-11-21 12:47:09.132] [INFO] [SoarBridgeServer] [INPUT] Step #6 | dc=9 | pos=(12,5) | is_moving=false | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.474] [INFO] [SoarBridgeServer] [INPUT] Step #7 | dc=11 | pos=(11,5) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:09.804] [INFO] [SoarBridgeServer] [INPUT] Step #8 | dc=12 | pos=(11,6) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:10.145] [INFO] [SoarBridgeServer] [INPUT] Step #9 | dc=13 | pos=(11,7) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:10.472] [INFO] [SoarBridgeServer] [INPUT] Step #10 | dc=14 | pos=(10,7) | is_moving=true | visible_events=[] | text_window=closed
                [2026-11-21 12:47:10.597] [INFO] [SoarBridgeServer] [INPUT] Step #11 | dc=16 | pos=(10,7) | is_moving=false | visible_events=[] | text_window=closed
            Output:
                I explored the map without finding anything.

            Input:
                [2026-12-02 07:54:43.832] [INFO] [SoarBridgeServer] [IMPORTANT] [INPUT] Step #72 | dc=1503 | pos=(10,6) | is_moving=true | visible_events=["switch:'switch A'@(12,4)", "door:'door A'@(8,6)"] | text_window=closed
                [2026-12-02 07:54:43.832] [INFO] [SoarBridgeServer] [IMPORTANT] [INPUT] Event seen for the FIRST TIME: 'door A' (class=door, id=2, note='') at (8, 6)
                [2026-12-02 07:54:43.833] [INFO] [SoarBridgeServer] [OUTPUT] Step #72 | Dispatching Soar command to RPG Maker: {'command': 'move-to', 'wme_string': '(M14 ^x 12 ^y 4)', 'y': 4, 'x': 12}
                [2026-12-02 07:54:44.067] [INFO] [SoarBridgeServer] [INPUT] Step #73 | dc=1505 | pos=(11,6) | is_moving=true | visible_events=["switch:'switch A'@(12,4)"] | text_window=closed
                [2026-12-02 07:54:44.400] [INFO] [SoarBridgeServer] [INPUT] Step #74 | dc=1506 | pos=(12,6) | is_moving=true | visible_events=["switch:'switch A'@(12,4)"] | text_window=closed
                [2026-12-02 07:54:44.700] [INFO] [SoarBridgeServer] [INPUT] Step #75 | dc=1508 | pos=(12,5) | is_moving=false | visible_events=["switch:'switch A'@(12,4)"] | text_window=closed
                [2026-12-02 07:54:45.771] [INFO] [SoarBridgeServer] [IMPORTANT] [INPUT] Step #76 | dc=1511 | pos=(12,5) | is_moving=false | visible_events=[] | text_window=closed
                [2026-12-02 07:54:45.772] [INFO] [SoarBridgeServer] [IMPORTANT] [INPUT] Lost sight of previously visible event: 'switch A' (class=switch, id=3) last seen at (12, 4)
            Output:
                When I came across door A, I headed for switch A, which I had already spotted, and pressed it.

            Input:
                (an activity whose first line has dc=412 and whose last line has dc=655, in which the agent
                 kept moving between frontier cells and saw no objects)
            Output:
                I explored the map for a long time without finding anything.
        """

        model_name = "claude-sonnet-4-6"   # local alternative: "qwen3:4b"
        # token usage of every call, written to the run's token usage report
        self.usage = TokenUsageTracker(name="log_narrate", model=model_name)

        # Claude via the Anthropic API (key read from .env).
        # No prompt caching here: this narrator makes one call per run, and the log that makes
        # up most of the prompt is different every run, so a cache entry would never be read
        # (and writing one costs 1.25x the input price).
        self.agent = create_agent(
            model=model_name,
            system_prompt=self.system_prompt
        )

        # Local Qwen3 4B served by Ollama (`ollama pull qwen3:4b`); set model_name to "qwen3:4b".
        # model = ChatOllama(
        #     model=model_name,
        #     temperature=1.0,   # Anthropic's default, which the Claude runs used
        #     num_ctx=65536,     # a full run log is ~30k tokens; Ollama silently drops the start of an over-long prompt
        #     reasoning=True,    # Qwen3 thinks first; keep the thinking out of the narrative text
        # )
        # self.agent = create_agent(
        #     model=model,
        #     system_prompt=self.system_prompt
        # )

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

        started = time.perf_counter()
        result = self.agent.invoke(
            {"messages": [{"role": "user", "content": prompt}]}
        )
        self.usage.record(log_path.name, result["messages"], started)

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
                    # skip non-text blocks such as Qwen3's "reasoning" block
                    if b.get("type", "text") == "text" and "text" in b:
                        parts.append(str(b["text"]))
                elif isinstance(b, str):
                    parts.append(b)
            return " ".join(parts).strip()
        content = getattr(message, "content", None)
        if isinstance(content, str):
            return content.strip()
        return str(message).strip()
