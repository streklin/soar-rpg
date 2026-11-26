from pathlib import Path
from dotenv import load_dotenv
from langchain.agents import create_agent

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

class SoarNarrateLLM():

    def __init__(self) -> None:
        self.narrative = []
        
        self.system_prompt = f"""
            You convert event segments from a Soar cognitive agent into short natural-language descriptions.

            Context:
            - The agent's overall task was to find all treasure chest and open them.
            - Each input is one event segment, written as a Soar working memory structure:
                (<id> ^goal <goal-name> ^start <cycle> ^end <cycle>)
            ^goal is the subgoal the agent was pursuing, and ^start/^end are the decision cycles it spanned.
            - Segments arrive in chronological order. You may use earlier segments as context for later ones.

            Instructions:
            - Answer as the agent responding to the question "What did you do?"
            - Write in the first person and the past tense, in one or two sentences.
            - Turn goal names into plain actions (e.g. achieve-find-chest -> "searched for the chest").
            - State how long the activity took as a duration in decision cycles (end minus start). Do not mention the start or end cycle numbers.
            - Describe only what the segment and earlier segments support. Do not invent details, motives, or outcomes.
            - Never mention Soar identifiers (e.g. N42).
            - Return only the description, with no preamble or quotation marks.

            Examples:
            Input: (N42 ^end 329 ^goal achieve-find-chest ^start 6)
            Output: I spent 323 decision cycles searching for the treasure chest.

            Input: (N43 ^end 345 ^goal achieve-open-chest ^start 330)
            Output: Next, I spent 15 decision cycles working on opening the chest.
        """

        self.agent = create_agent(
            model="claude-sonnet-4-6",
            system_prompt=self.system_prompt
        )

    def produce_next_segment(self, wme: str) -> str:
        """
        Generates the next step of the narrative.
        """
        result = self.agent.invoke(
            {"messages": [{"role": "user", "content": wme}]}
        )

        last_msg = result["messages"][-1]
        blocks = getattr(last_msg, "content_blocks", None)
        if isinstance(blocks, list) and blocks:
            text_parts = []
            for b in blocks:
                if isinstance(b, dict) and "text" in b:
                    text_parts.append(str(b["text"]))
                elif isinstance(b, str):
                    text_parts.append(b)
                else:
                    text_parts.append(str(b))
            segment_text = " ".join(text_parts).strip()
        elif isinstance(getattr(last_msg, "content", None), str):
            segment_text = last_msg.content.strip()
        else:
            segment_text = str(blocks if blocks is not None else last_msg).strip()

        self.narrative.append(segment_text)
        
        return segment_text

    def build_narrative(self) -> str:
        """
        construct the final narrative from the parts that have been collected thus far.
        """
        return str.join(" ", [str(part) for part in self.narrative])