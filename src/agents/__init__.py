from .orchestrator import OrchestratorAgent
from .orchestrator_v2 import OrchestratorAgentV2
from .orchestrator_v3 import OrchestratorAgentV3


def get_agents():
    return {
        agent.version: agent
        for agent in (OrchestratorAgent(), OrchestratorAgentV2(), OrchestratorAgentV3())
    }
