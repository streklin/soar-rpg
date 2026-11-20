from langchain.agents import create_agent

class SoarNarrateLLM():

    def __init__(self) -> None:
        self.narrative = []
        
        self.system_prompt = f"""
            You are an expert at converting WME's from the Soar Cognitive Architecture into one or two sentence descriptions.
            You are providing descriptions for an agent whose overall goal was to search for an open treasure chests.
            You will be given a WME describing an event segment from the Agents experiences.
            You will return a natural language description of that event segment.

            Assume that system is answering the question: "What did you do?" when formating the sentence.
        """

        self.agent = create_agent(
            model="claude-sonnet-4-6",
            system_prompt=self.system_prompt
        )

    def produce_next_segment(self, wme: str) -> str:
        """
        
        """
        result = self.agent.invoke(
            {"messages": [{"role": "user", "content": wme}]}
        )

        result = result["messages"][-1].content_blocks

        self.narrative.append(result)
        
        return result