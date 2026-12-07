"""Run with: python examples/lifecycle.py. No credentials or external services."""
import asyncio

from fast_video_agent.base.app import ChatApplication
from fast_video_agent.base.evaluate import EvaluateModule
from fast_video_agent.base.http import HttpInterface
from fast_video_agent.base.query import QueryModule
from fast_video_agent.base.reply import ReplyModule
from fast_video_agent.base.services.model_provider import DemoModel
from fast_video_agent.base.think import ThinkModule


class VideoBriefApplication(ChatApplication):
    def initialize(self):
        self.add_think_module(ThinkModule(prompt="分析视频需求：{input}"), "brief")
        self.add_query_module(QueryModule(records=[{"text": "产品视频需要清晰的核心卖点和结尾引导"}]),
                              "knowledge", variable_name="input")
        self.add_reply_module(ReplyModule(prompt="需求：{input}。规划：{brief}。参考：{knowledge}"), "draft")
        self.add_evaluate_module(EvaluateModule(model=DemoModel(response="本地规则演示：请人工确认脚本")), "review")
        self.add_http_interface(HttpInterface(), "/chat")

    def update_store(self, store, think_results, query_results):
        store.brief = think_results["brief"]
        store.knowledge = query_results["knowledge"]
        return store

    def gen_reply_inputs(self, store, inference_inputs):
        return {"input": inference_inputs["input"], "brief": store.brief, "knowledge": store.knowledge}

    def process_inference_results(self, request_id, reply_results, evaluate_results, store):
        return {"request_id": request_id, "draft": reply_results, "evaluation": evaluate_results,
                "store": store.to_dict()}


async def main():
    application = VideoBriefApplication()
    try:
        result = await application.inference("demo", {"input": "产品视频"})
        print(result)
    finally:
        await application.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
