"""Installed, offline example of all four TelSale-style module stages."""

import json

from .base.app import ChatApplication
from .base.evaluate import EvaluateModule
from .base.query import QueryModule
from .base.reply import ReplyModule
from .base.services.model_provider import DemoModel
from .base.think import ThinkModule


class BriefThink(ThinkModule):
    def initialize_prompt(self):
        return "提取视频主题：{message}"


class BriefReply(ReplyModule):
    def initialize_prompt(self):
        return "根据主题 {topic} 和资料 {knowledge}，提供视频创作建议。"


class BriefEvaluate(EvaluateModule):
    def initialize_prompt(self):
        return "检查创作建议是否完整：{reply}"


class LifecycleDemoApplication(ChatApplication):
    def initialize(self):
        self.add_think_module(BriefThink(), "brief")
        self.add_query_module(
            QueryModule(
                records=[
                    {"text": "视频 制作 产品：先展示使用场景，再说明卖点，最后引导行动。"},
                    {"text": "美食 探店：展示环境、菜品和试吃感受。"},
                ]
            ),
            "knowledge",
        )
        self.add_reply_module(BriefReply(), "reply", is_initial_stage=True)
        self.add_evaluate_module(BriefEvaluate(), "quality")

    def gen_think_and_query_inputs(self, inference_inputs, **kwargs):
        message = inference_inputs.get("message", "制作产品视频")
        return {"brief": {"message": message}, "knowledge": {"query_content": message}}

    def update_store(self, store, think_results, query_results, **kwargs):
        store.topic = think_results["brief"]
        store.knowledge = query_results["knowledge"]
        return store

    def gen_reply_inputs(self, store, **kwargs):
        return {
            "reply": {
                "topic": store.topic,
                "knowledge": json.dumps(store.knowledge, ensure_ascii=False),
            }
        }

    def process_inference_results(
        self, request_id, store, reply_results, evaluate_results, **kwargs
    ):
        return {
            "requestId": request_id,
            "mode": "demo",
            "simulated": True,
            "store": store.to_dict(),
            "reply": reply_results,
            "evaluation": evaluate_results,
        }


def create_lifecycle_demo(logger=None, scheduler=None):
    return LifecycleDemoApplication(model=DemoModel(), logger=logger, scheduler=scheduler)
