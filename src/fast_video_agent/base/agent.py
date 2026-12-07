from __future__ import annotations

from pathlib import Path

from .services.execution_guard import validate_review


class Agent:
    """Override hooks here to add an agent without editing the durable runner."""

    version = "V2"
    parallel_safe_tools = frozenset({"gen_scripts", "select_tts", "select_background_music"})

    def build_tools(self, registry: dict) -> dict:
        return registry

    def build_system_prompt(self) -> str:
        return "Use the available tools to complete the user's request. Never invent tool results."

    def process_plan_tool_result(self, calls: list[dict]) -> list[dict]:
        return (
            calls
            if len(calls) <= 1 or all(call["name"] in self.parallel_safe_tools for call in calls)
            else calls[:1]
        )

    def evaluate_replan(self, messages: list[dict], calls: list[dict]) -> str | None:
        return None

    def validate_skill_review(self, original, current) -> None:
        validate_review(original, current, self.version)

    def should_enable_thinking(self, reviewing: bool) -> bool:
        return not reviewing

    def should_accept_no_tool_response(
        self, content: str, assets: list[dict], *, demo=False
    ) -> str | None:
        candidates = [
            asset
            for asset in assets
            if asset["status"] == "ready" and asset["type"] == "video" and asset.get("url")
        ]
        return candidates[-1]["url"] if candidates else None

    def output_result(self, url: str) -> str:
        return url

    def set_params(self) -> dict:
        return {}

    def update_by_config(self, values: dict) -> None:
        pass

    def extend_tool_context(self, context):
        return context

    def build_ai_message(self, content, calls):
        import json

        message = {"role": "assistant", "content": content or ""}
        if calls:
            message["tool_calls"] = [
                {
                    "id": call["id"],
                    "type": "function",
                    "function": {
                        "name": call["name"],
                        "arguments": json.dumps(call["arguments"], ensure_ascii=False),
                    },
                }
                for call in calls
            ]
        return message


class VideoAgent(Agent):
    def build_system_prompt(self) -> str:
        path = (
            Path(__file__).resolve().parents[1]
            / "prompts"
            / f"orchestrator_{self.version.lower()}.md"
        )
        return path.read_text(encoding="utf-8").replace(
            "{{SKILL_INDEX}}", "工具 SKILL 由运行框架在调用前按需加载。"
        )

    def should_accept_no_tool_response(self, content, assets, *, demo=False):
        ready = [asset for asset in assets if asset["status"] == "ready"]
        required = {"gen_tts_cosyvoice", "add_background_music"}
        if self.version == "V1" and not demo:
            required.add("lip_sync")
        by_id = {asset["id"]: asset for asset in ready}

        def lineage(asset, visited=None):
            visited = set() if visited is None else visited
            if asset["id"] in visited:
                return set()
            visited.add(asset["id"])
            labels = {asset["label"]}
            parents = asset.get(
                "parent_asset_ids", asset.get("metadata", {}).get("parent_asset_ids", [])
            )
            for parent in parents:
                if parent in by_id:
                    labels.update(lineage(by_id[parent], visited))
            return labels

        final = [
            asset
            for asset in ready
            if asset["label"] == "add_background_music"
            and asset.get("type") == "video"
            and asset.get("url")
            and required.issubset(lineage(asset))
        ]
        return final[-1]["url"] if final else None
