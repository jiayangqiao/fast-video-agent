"""Optional Gradio adapter; importing the framework never imports Gradio."""
import inspect
from contextlib import AsyncExitStack
from uuid import uuid4

from .module import call_hook
from .store import Store


class FrontInterface:
    def __init__(self):
        self.path = "/ui"
        self.module_name = type(self).__name__
        self.chat_application = None
        self._mounted = False
        self._lifespan = None
        self._gradio_app = None
        self._blocks = None

    def set_store_class(self):
        return Store

    def gen_request(self, request_id, chat_contents, user_reply, store):
        return {"input": user_reply, "history": chat_contents}

    def update_store(self, request_id, inference_results, store):
        return store

    def process_inference_results(self, request_id, inference_results, store):
        return str(inference_results)

    async def interact(self, user_reply: str, chat_contents: list, store: Store | None = None):
        request_id = uuid4().hex
        if store is None:
            store_class = await call_hook(self.set_store_class)
            store = store_class()
        inputs = await call_hook(self.gen_request, request_id=request_id, chat_contents=chat_contents,
                                 user_reply=user_reply, store=store)
        result = await self.chat_application.dispatch(request_id, inputs)
        store = await call_hook(self.update_store, request_id=request_id, inference_results=result, store=store)
        text = await call_hook(self.process_inference_results, request_id=request_id,
                               inference_results=result, store=store)
        return str(text), store

    async def mount(self, app):
        if self._mounted:
            if self._lifespan is None:
                await self._start_front()
            return app
        try:
            import gradio as gr
        except ImportError as error:
            raise RuntimeError("Install fast-video-agent[gradio] to enable the optional Gradio interface.") from error
        with gr.Blocks(title=self.module_name) as demo:
            state = gr.State(value=None)

            async def respond(message, history, session_store):
                return await self.interact(message, history, session_store)

            options = {"type": "messages"} if "type" in inspect.signature(gr.ChatInterface).parameters else {}
            gr.ChatInterface(fn=respond, additional_inputs=[state], additional_outputs=[state], **options)
        parent_lifespan = app.router.lifespan_context
        mounted = gr.mount_gradio_app(app, demo, path=self.path)
        # Gradio normally starts its child via a newly wrapped parent lifespan.
        # This adapter is mounted *inside* application startup, so that wrapper
        # would never be entered. Own the child lifecycle explicitly instead.
        app.router.lifespan_context = parent_lifespan
        self._gradio_app = next(route.app for route in reversed(app.routes)
                                if getattr(route, "path", None) == self.path)
        self._blocks = demo
        await self._start_front()
        self._mounted = True
        return mounted

    async def _start_front(self):
        self._lifespan = AsyncExitStack()
        try:
            await self._lifespan.enter_async_context(self._gradio_app.router.lifespan_context(self._gradio_app))
            self._blocks.run_startup_events()
            await self._blocks.run_extra_startup_events()
        except BaseException:
            await self.shutdown()
            raise

    async def shutdown(self):
        if self._blocks is not None:
            self._blocks.close(verbose=False)
        if self._lifespan is not None:
            await self._lifespan.aclose()
            self._lifespan = None
