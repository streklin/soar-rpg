from pathlib import Path
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.messages import SystemMessage
from langchain_ollama import ChatOllama
import time
from soar_bridge.token_usage import TokenUsageTracker

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

class SoarNarrateLLM():

    def __init__(self) -> None:
        self.narrative = []
        # (segment WME string, generated description) pairs, sent back as context with each new segment
        self.history = []

        self.system_prompt = """
            You turn event segments from a game-playing agent into a short first-person story of what it did.

            The world:
            - I explored a map looking for treasure chests to open.
            - Closed doors can block the way. Each door is opened by the switch with the same name (switch A opens door A).
            - Monsters can also block the way. Fighting one costs 25-50 health, and reaching 0 health means losing.
            - Potions fully restore health. I look for one when my health drops below 50.
            - I open a chest, press a switch, fight a monster, or drink a potion by walking into it.

            Segment format:
                (<id> ^goal <goal-name> ^start <number> ^end <number> [other attributes])
            Attributes can appear in any order. ^start and ^end only tell you how long the activity lasted
            (see the timing rule below); they are not times to report.

            Goal names:
                achieve-find-chest      - exploring the map looking for a treasure chest.
                achieve-open-chest      - going to a chest I had found and opening it.
                discover-door           - coming across closed door <^door>.
                achieve-find-switch     - exploring the map looking for switch <^switch> (for the door of the same name).
                achieve-press-switch    - going to switch <^switch> I had found and pressing it.
                low-health              - noticing my health had dropped to <^hp> out of <^max-hp>, so I needed a potion.
                achieve-find-potion     - exploring the map looking for a potion.
                achieve-drink-potion    - going to a potion I had found and drinking it. ^healed is the health it
                                          restored and ^hp-after my health afterwards, when present.
                blocked-by-monster      - realising monster <^monster> was blocking my way, with nowhere else left to explore.
                achieve-find-monster    - looking for monster <^monster>.
                achieve-defeat-monster  - going to monster <^monster> and fighting it. ^damage is the health I lost and
                                          ^hp-after my health afterwards, when present.
                died                    - my health reached 0 and I was defeated, losing the game.
                objective-achieved      - having opened the treasure chest, I had achieved my goal and the game was won.
            ^success true means the chest was opened, the switch pressed, the potion drunk, or the monster defeated;
            say plainly that it happened (e.g. "I opened the chest"), not just that I went to do it.
            ^success false means I stopped before finishing; say so plainly without guessing why.

            Timing rule:
            - Work out end minus start. If it is more than 200, say the activity took a long time
              (e.g. "for a long time", "it took me a long time to...").
            - Otherwise, say nothing at all about how long it took: no durations and no words like "quickly",
              "briefly", or "soon".
            - Never mention numbers of cycles, decision cycles, steps, or the start and end values.

            Instructions:
            - Segments arrive in chronological order. You are given the earlier segments and how they were described,
              followed by the next segment. Describe only the next segment; use the earlier ones to connect the story
              (e.g. why I was looking for a switch), but don't repeat what they already said.
            - Answer as the agent responding to the question "What did you do?", in the first person and the past
              tense, in one or two sentences.
            - Describe only what the segments support. Don't invent details, motives, locations, or outcomes.
            - Never mention Soar identifiers (e.g. N42) or goal names (e.g. achieve-find-chest).
            - Return only the description, with no preamble or quotation marks.

            Examples:
            Next segment: (N42 ^end 446 ^goal achieve-find-chest ^start 7)
            Output: I explored for a long time in search of a treasure chest.

            Next segment: (N43 ^door A ^end 40 ^goal discover-door ^start 40)
            Output: Along the way I came across door A, which was closed.

            Next segment: (N44 ^end 59 ^goal achieve-find-switch ^start 47 ^switch A)
            Output: To get through door A, I looked for switch A.

            Next segment: (N45 ^end 84 ^goal achieve-press-switch ^start 60 ^success true ^switch A)
            Output: Once I found it, I went to switch A and pressed it.

            Next segment: (N46 ^end 125 ^goal achieve-open-chest ^start 120 ^success true)
            Output: I then went to the chest and opened it.

            Next segment: (N54 ^end 126 ^goal objective-achieved ^start 126)
            Output: With the treasure chest open, I had achieved my goal and won the game.

            Next segment: (N47 ^end 98 ^goal achieve-press-switch ^start 90 ^success false ^switch B)
            Output: I headed for switch B but stopped before pressing it.

            Next segment: (N48 ^end 56 ^goal low-health ^hp 40 ^max-hp 100 ^start 56)
            Output: My health had dropped to 40 out of 100, so I needed to find a potion.

            Next segment: (N49 ^end 386 ^goal achieve-find-potion ^start 60)
            Output: It took me a long time to find a potion.

            Next segment: (N50 ^end 400 ^goal achieve-drink-potion ^healed 60 ^hp-after 100 ^start 387 ^success true)
            Output: I got to the potion and drank it, which restored 60 health and left me at full strength.

            Next segment: (N51 ^end 5 ^goal blocked-by-monster ^monster A ^start 5)
            Output: With nowhere left to explore, I realised monster A was blocking my way.

            Next segment: (N52 ^damage 42 ^end 64 ^goal achieve-defeat-monster ^hp-after 58 ^monster A ^start 8 ^success true)
            Output: I went to monster A and defeated it, losing 42 health in the fight.

            Next segment: (N53 ^end 139 ^goal died ^start 139)
            Output: My health ran out, and I was defeated.
        """

        model_name = "claude-sonnet-4-6"   # local alternative: "qwen3:4b"
        # token usage of every call, written to the run's token usage report
        self.usage = TokenUsageTracker(name="soar_narrate", model=model_name)

        # Claude via the Anthropic API (key read from .env).
        # Prompt caching: the system prompt (~1.5k tokens, above Sonnet 4.6's 1,024-token
        # minimum) is identical on every segment call, so it is marked as a cache breakpoint.
        # The first call writes it (1.25x input price) and later calls within 5 minutes of
        # each other read it (0.1x). Segments arrive seconds apart, so the cache stays warm
        # for the whole narration. The user message (earlier segments + next segment) comes
        # after the breakpoint and is sent uncached.
        self.agent = create_agent(
            model=model_name,
            system_prompt=SystemMessage(content=[{
                "type": "text",
                "text": self.system_prompt,
                "cache_control": {"type": "ephemeral"},
            }])
        )

        # Local Qwen3 4B served by Ollama (`ollama pull qwen3:4b`); set model_name to "qwen3:4b".
        # model = ChatOllama(
        #     model=model_name,
        #     temperature=1.0,   # Anthropic's default, which the Claude runs used
        #     num_ctx=16384,     # system prompt + earlier segments stay well under this
        #     reasoning=True,    # Qwen3 thinks first; keep the thinking out of the narrative text
        # )
        # self.agent = create_agent(
        #     model=model,
        #     system_prompt=self.system_prompt
        # )

    def produce_next_segment(self, wme: str) -> str:
        """
        Generates the next step of the narrative.
        """
        started = time.perf_counter()
        result = self.agent.invoke(
            {"messages": [{"role": "user", "content": self._build_user_message(wme)}]}
        )
        self.usage.record(wme, result["messages"], started)

        last_msg = result["messages"][-1]
        blocks = getattr(last_msg, "content_blocks", None)
        if isinstance(blocks, list) and blocks:
            text_parts = []
            for b in blocks:
                if isinstance(b, dict):
                    # skip non-text blocks such as Qwen3's "reasoning" block
                    if b.get("type", "text") == "text" and "text" in b:
                        text_parts.append(str(b["text"]))
                elif isinstance(b, str):
                    text_parts.append(b)
            segment_text = " ".join(text_parts).strip()
        elif isinstance(getattr(last_msg, "content", None), str):
            segment_text = last_msg.content.strip()
        else:
            segment_text = str(blocks if blocks is not None else last_msg).strip()

        self.narrative.append(segment_text)
        self.history.append((wme, segment_text))

        return segment_text

    def _build_user_message(self, wme: str) -> str:
        """
        Each agent.invoke() call is independent (no conversation memory), so the earlier segments
        and their descriptions are included explicitly for context.
        """
        if not self.history:
            return f"Earlier segments: none\n\nNext segment: {wme}"
        earlier = "\n".join(f"- {seg} -> {text}" for seg, text in self.history)
        return f"Earlier segments:\n{earlier}\n\nNext segment: {wme}"

    def build_narrative(self) -> str:
        """
        construct the final narrative from the parts that have been collected thus far.
        """
        return str.join(" ", [str(part) for part in self.narrative])