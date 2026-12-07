import asyncio

import pytest

from fast_video_agent.base.app import ChatApplication
from fast_video_agent.base.evaluate import EvaluateModule
from fast_video_agent.base.module import PromptModule
from fast_video_agent.base.private import PrivateModel
from fast_video_agent.base.query import QueryModule
from fast_video_agent.base.reply import ReplyModule
from fast_video_agent.base.services.model_provider import DemoModel
from fast_video_agent.base.store import current_context
from fast_video_agent.base.think import ThinkModule


class LifecycleApp(ChatApplication):
    def initialize(self):
        self.add_think_module(ThinkModule(prompt="{input}"), "thought")
        self.add_query_module(QueryModule(records=[{"text": "video tip"}]), "lookup", variable_name="input")
        self.add_reply_module(ReplyModule(prompt="{text}"), "draft")
        self.add_evaluate_module(EvaluateModule(model=DemoModel(response="approved")), "review")

    async def load_store(self, store, inference_inputs):
        store.value = inference_inputs["input"]
        return store

    def gen_think_and_query_inputs(self, store, think_results, current_round_index):
        if current_round_index:
            assert think_results[0]["thought"] == "[本地演示] " + store.value
        return [{"thought": {"input": store.value}, "lookup": {"input": "video"}},
                {"thought": {"input": store.value + "-second"}}]

    async def update_store(self, store, think_results):
        await asyncio.sleep(0)
        assert self.store is store
        store.thoughts = think_results
        return store

    def gen_reply_inputs(self, store):
        return {"text": store.value}

    def process_inference_results(self, store, evaluate_results, reply_results):
        return store.to_dict(), evaluate_results, reply_results


@pytest.mark.asyncio
async def test_multiround_isolation_and_model_override():
    app = LifecycleApp()
    results = await asyncio.gather(app.inference("a", {"input": "first"}), app.inference("b", {"input": "second"}))
    for result, value in zip(results, ["first", "second"]):
        store, evaluation, reply = result
        assert store["value"] == value
        assert store["thoughts"][1]["thought"] == f"[本地演示] {value}-second"
        assert evaluation == {"review": "approved"}
        assert reply == f"[本地演示] {value}"
    assert current_context.get() is None
    assert len(app.think_modules) == 1
    await app.shutdown()


@pytest.mark.asyncio
async def test_same_round_concurrency_and_stage_filter():
    started = asyncio.Event()
    count = 0

    async def responder(messages, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            started.set()
        await asyncio.wait_for(started.wait(), timeout=1)
        return "parallel"

    class App(ChatApplication):
        def initialize(self):
            self.add_think_module(ThinkModule(model=DemoModel(responder=responder)), "one", white_list=["ready"])
            self.add_think_module(ThinkModule(model=DemoModel(responder=responder)), "two")
            self.add_think_module(ThinkModule(), "skipped", black_list=["ready"])
            self.add_reply_module(ReplyModule(), "ready")

        def process_inference_results(self, think_results):
            return think_results

    app = App()
    assert await app.inference("x", {"input": "test"}) == {"one": "parallel", "two": "parallel"}
    assert count == 2
    await app.shutdown()


@pytest.mark.asyncio
async def test_failed_parallel_module_cancels_siblings_and_resets_context():
    active, cancelled = asyncio.Event(), asyncio.Event()

    async def blocked(messages, **kwargs):
        active.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    async def failed(messages, **kwargs):
        await active.wait()
        raise ValueError("model failed")

    app = ChatApplication()
    app.add_think_module(ThinkModule(model=DemoModel(responder=blocked)), "blocked")
    app.add_think_module(ThinkModule(model=DemoModel(responder=failed)), "failed")
    with pytest.raises(ValueError, match="model failed"):
        await app.inference("error", {"input": "x"})
    assert cancelled.is_set()
    assert current_context.get() is None
    await app.shutdown()


def test_duplicate_and_invalid_filters():
    app = ChatApplication()
    app.add_think_module(ThinkModule(), "same")
    with pytest.raises(ValueError, match="Duplicate"):
        app.add_query_module(QueryModule(), "same")
    with pytest.raises(ValueError, match="cannot both"):
        app.add_think_module(ThinkModule(), "another", white_list=[], black_list=[])


@pytest.mark.asyncio
async def test_multimodal_prompt_and_missing_values():
    module = PromptModule(model=DemoModel(), prompt="Hello {name} {photo:image} JSON {{\"a\": 1}}")
    await module.setup()
    content = module.render_messages(name="reader", photo={"base64": "YWJj", "media_type": "image/jpeg"})[0]["content"]
    assert content[0]["text"] == "Hello reader "
    assert content[1]["image_url"]["url"] == "data:image/jpeg;base64,YWJj"
    assert content[2]["text"] == ' JSON {"a": 1}'
    with pytest.raises(ValueError, match="Missing prompt input"):
        module.render_messages(name="reader")
    with pytest.raises(RuntimeError, match="await"):
        ThinkModule(model=DemoModel()).think("id", input="x")


@pytest.mark.asyncio
async def test_private_model_request_id_and_timeout():
    class Model(PrivateModel):
        def inference(self, request_id, prompt):
            return f"{request_id}:{prompt}"
    module = ThinkModule(model=Model())
    assert await module.async_think("trace", input="x") == "trace:x"

    async def never(messages, **kwargs):
        await asyncio.Event().wait()
    timed = ThinkModule(model=DemoModel(responder=never), timeout=0.01)
    with pytest.raises(TimeoutError):
        await timed.async_think("timeout", input="x")


@pytest.mark.asyncio
async def test_modules_callable_directly_with_application_defaults():
    app = ChatApplication(model=DemoModel(response="application-default"))
    app.add_think_module(ThinkModule(), "think")
    app.add_reply_module(ReplyModule(), "reply")
    app.add_query_module(QueryModule(records=[{"text": "video record", "private": "omit"}]),
                         "lookup", variable_name="input", result_fields=["text"])
    assert await app.think("trace", input="x") == {"think": "application-default"}
    assert await app.reply("trace", input="x") == "application-default"
    assert await app.query("trace", input="video") == {"lookup": [{"text": "video record", "score": 1.0}]}
    await app.shutdown()


@pytest.mark.asyncio
async def test_startup_is_idempotent_and_restart_does_not_duplicate_routes():
    class App(ChatApplication):
        count = 0
        async def initialize(self):
            self.count += 1
            self.add_reply_module(ReplyModule(), "reply")
    app = App()
    await asyncio.gather(app.startup(), app.startup())
    count = len(app.create_app().routes)
    await app.shutdown()
    await app.startup()
    assert app.count == 1
    assert len(app.create_app().routes) == count
    assert await app.inference("restart", {"input": "ready"}) == "[本地演示] ready"
    await app.shutdown()
