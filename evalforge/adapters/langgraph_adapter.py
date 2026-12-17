"""LangGraph StateGraph orchestration over the same isolated step I/O."""
from typing import TypedDict

from evalforge.adapters.base import AgentAdapter, Trace
from evalforge.adapters.providers import ModelClient, ConfigurationError
from evalforge.adapters.raw_loop_adapter import RunSession
from evalforge.failure_injection import FaultInjector
from evalforge.tasks.loader import Task


class GraphState(TypedDict):
    session: RunSession


class LangGraphAdapter(AgentAdapter):
    def __init__(self, client: ModelClient, injector: FaultInjector | None = None):
        self.client, self.injector = client, injector
        try:
            from langgraph.graph import START, END, StateGraph
        except ImportError:
            raise ConfigurationError("Install LangGraph via pip install -e '.[langgraph]'") from None
        graph = StateGraph(GraphState)

        def step(state: GraphState):
            state["session"].step()
            return {"session": state["session"]}

        def next_node(state: GraphState):
            return END if state["session"].done else "step"

        graph.add_node("step", step)
        graph.add_edge(START, "step")
        graph.add_conditional_edges("step", next_node, {"step": "step", END: END})
        self.graph = graph.compile()

    def run(self, task: Task) -> Trace:
        session = RunSession(task, self.client, "langgraph", self.injector)
        result = self.graph.invoke({"session": session}, config={"recursion_limit": task.max_steps + 5})
        return result["session"].finish()
