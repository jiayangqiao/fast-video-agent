from ..base.agent import VideoAgent


class OrchestratorAgentV2(VideoAgent):
    """Dynamic scene structure; retains the original V2 review policy."""

    version = "V2"

    def should_enable_thinking(self, reviewing: bool) -> bool:
        return True
