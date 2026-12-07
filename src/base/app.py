"""An explicit, async-first implementation of the TelSale module lifecycle."""
import asyncio
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query

from .evaluate import EvaluateModule
from .log import RequestLogger
from .module import call_hook
from .query import QueryModule
from .reply import ReplyModule
from .services.model_provider import DemoModel
from .store import InferenceContext, Store, current_context
from .think import ThinkModule


class ChatApplication:
    def __init__(self, model=None, application_name: str = "Fast Video Agent",
                 logger: RequestLogger | None = None, scheduler=None):
        self.model = model or DemoModel()
        self.application_name = application_name
        self.logger = logger or RequestLogger()
        self.scheduler = scheduler
        self.think_modules, self.query_modules = {}, {}
        self.reply_modules, self.evaluate_modules = {}, {}
        self.http_interfaces, self.http_backend_interfaces, self.front_interfaces = {}, {}, {}
        self._filters, self._query_options, self._paths = {}, {}, set()
        self._initial_stage = None
        self._started = False
        self._initialized = False
        self._startup_lock = asyncio.Lock()
        self._app = None

    @property
    def context(self) -> InferenceContext:
        context = current_context.get()
        if context is None:
            raise RuntimeError("No active inference context.")
        return context

    @property
    def store(self) -> Store:
        return self.context.store

    @property
    def current_stage(self):
        context = current_context.get()
        return context.current_stage if context else self._initial_stage

    @current_stage.setter
    def current_stage(self, value):
        self.context.current_stage = value

    def initialize(self):
        """Register application modules and transport adapters here."""

    def _register(self, registry, module, module_name, expected, white_list=None, black_list=None):
        if self._started:
            raise RuntimeError("Register modules before startup.")
        if not isinstance(module, expected):
            raise TypeError(f"Expected {expected.__name__}.")
        if white_list is not None and black_list is not None:
            raise ValueError("white_list and black_list cannot both be configured.")
        name = module_name or type(module).__name__
        all_names = set(self.think_modules) | set(self.query_modules) | set(self.reply_modules) | set(self.evaluate_modules)
        if name in all_names:
            raise ValueError(f"Duplicate module name: {name}")
        registry[name] = module
        module.module_name, module.logger = name, self.logger
        module.application_name = self.application_name
        self._filters[name] = (set(white_list) if white_list is not None else None,
                               set(black_list) if black_list is not None else None)
        return module

    def add_think_module(self, think_module, module_name=None, white_list=None, black_list=None):
        return self._register(self.think_modules, think_module, module_name, ThinkModule, white_list, black_list)

    def add_reply_module(self, reply_module, module_name=None, is_initial_stage=False):
        module = self._register(self.reply_modules, reply_module, module_name, ReplyModule)
        if is_initial_stage or self._initial_stage is None:
            self._initial_stage = module.module_name
        return module

    def add_evaluate_module(self, evaluate_module, module_name=None, white_list=None, black_list=None):
        return self._register(self.evaluate_modules, evaluate_module, module_name, EvaluateModule, white_list, black_list)

    def add_query_module(self, query_module, module_name=None, variable_name="query_content", query_field="text",
                         top_k=5, result_fields=None, min_score=None, white_list=None, black_list=None):
        module = self._register(self.query_modules, query_module, module_name, QueryModule, white_list, black_list)
        self._query_options[module.module_name] = dict(variable_name=variable_name, query_field=query_field,
                                                      top_k=top_k, result_fields=result_fields, min_score=min_score)
        return module

    def _add_interface(self, registry, interface, path, module_name):
        if self._started:
            raise RuntimeError("Register interfaces before startup.")
        if not path.startswith("/") or path in self._paths or path in {"/log", "/health"}:
            raise ValueError(f"Invalid or duplicate interface path: {path}")
        name = module_name or type(interface).__name__
        if name in registry:
            raise ValueError(f"Duplicate interface name: {name}")
        self._paths.add(path)
        registry[name] = interface
        interface.path, interface.module_name, interface.chat_application = path, name, self
        return interface

    def add_http_interface(self, http_interface, path, module_name=None):
        return self._add_interface(self.http_interfaces, http_interface, path, module_name)

    def add_http_backend_interface(self, http_interface, path, module_name=None):
        return self._add_interface(self.http_backend_interfaces, http_interface, path, module_name)

    def add_front_interface(self, front_interface, module_name=None, path="/ui"):
        return self._add_interface(self.front_interfaces, front_interface, path, module_name)

    def check_module_available(self, module, stage=None):
        name = module if isinstance(module, str) else module.module_name
        allow, deny = self._filters.get(name, (None, None))
        stage = stage if stage is not None else self.current_stage
        return (allow is None or stage in allow) and (deny is None or stage not in deny)

    async def startup(self):
        async with self._startup_lock:
            if self._started:
                return
            if not self._initialized:
                await call_hook(self.initialize)
                self._initialized = True
            for module in [*self.think_modules.values(), *self.reply_modules.values(), *self.evaluate_modules.values()]:
                await module.setup(model=self.model)
            app = self.create_app()
            for interface in [*self.http_interfaces.values(), *self.http_backend_interfaces.values()]:
                await interface.mount(app)
            for interface in self.front_interfaces.values():
                self._app = await interface.mount(self._app)
            self._started = True

    async def shutdown(self):
        for interface in self.front_interfaces.values():
            await interface.shutdown()
        providers = {id(self.model): self.model}
        for module in [*self.think_modules.values(), *self.reply_modules.values(), *self.evaluate_modules.values()]:
            if module.model is not None:
                providers[id(module.model)] = module.model
        for model in providers.values():
            await model.aclose()
        self._started = False

    def create_app(self) -> FastAPI:
        if self._app is not None:
            return self._app

        @asynccontextmanager
        async def lifespan(app):
            await self.startup()
            try:
                yield
            finally:
                await self.shutdown()

        app = FastAPI(title=self.application_name, lifespan=lifespan)

        @app.get("/health")
        async def health():
            return {"status": "ok", "application": self.application_name}

        @app.get("/log")
        async def search_log(request_id: str | None = None, text: str | None = None,
                             start: str | None = None, end: str | None = None,
                             limit: int = Query(100, ge=1, le=1000)):
            try:
                return self.logger.search(request_id=request_id, text=text, start=start, end=end, limit=limit)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

        self._app = app
        return app

    def run(self, host="127.0.0.1", port=8000):
        import uvicorn
        uvicorn.run(self.create_app(), host=host, port=port)

    def set_store_class(self, **kwargs):
        return Store

    def load_store(self, store, inference_inputs, **kwargs):
        return store

    def update_original_chat_stage(self, inference_inputs, **kwargs):
        return inference_inputs.get("stage", self._initial_stage)

    def gen_think_and_query_inputs(self, inference_inputs, **kwargs):
        return {name: inference_inputs.get(name, inference_inputs)
                for name in [*self.think_modules, *self.query_modules]}

    def update_store(self, store, **kwargs):
        return store

    def update_chat_stage(self, original_chat_stage, **kwargs):
        return original_chat_stage

    def gen_reply_inputs(self, current_chat_stage, inference_inputs, **kwargs):
        return {current_chat_stage: inference_inputs.get(current_chat_stage, inference_inputs)}

    def gen_evaluate_inputs(self, reply_results, **kwargs):
        return {name: {"input": reply_results, "reply": reply_results} for name in self.evaluate_modules}

    def process_inference_results(self, reply_results, **kwargs):
        return reply_results

    def request_preprocess(self, **kwargs):
        return self.inference

    async def dispatch(self, request_id: str, request_inputs: dict):
        handler = await call_hook(self.request_preprocess, request_id=request_id, request_inputs=request_inputs)
        if not callable(handler):
            raise TypeError("request_preprocess() must return an inference callable.")
        return await call_hook(handler, request_id=request_id, request_inputs=request_inputs)

    def _hook_inputs(self, context):
        return dict(request_id=context.request_id, store=context.store, inference_inputs=context.inference_inputs,
                    original_chat_stage=context.original_stage, current_chat_stage=context.current_stage,
                    think_results=context.think_results, query_results=context.query_results,
                    reply_results=context.reply_results, evaluate_results=context.evaluate_results)

    async def _invoke(self, name, context, **extra):
        started = time.perf_counter()
        status, result, error_type = "success", None, None
        try:
            result = await call_hook(getattr(self, name), **{**self._hook_inputs(context), **extra})
            return result
        except BaseException as error:
            status = "failed"
            error_type = type(error).__name__
            raise
        finally:
            self.logger.write(request_id=context.request_id, application_name=self.application_name,
                              method=name, module_type="app", status=status, error_type=error_type,
                              duration_ms=round((time.perf_counter() - started) * 1000, 3), result=result)

    async def _parallel(self, inputs: dict, request_id: str, registries: list[tuple[dict, str]], stage):
        tasks, keys = [], []
        known = {name for registry, _ in registries for name in registry}
        unknown = set(inputs) - known
        if unknown:
            raise ValueError(f"Unknown module names: {', '.join(sorted(unknown))}")
        for registry, method in registries:
            for name, value in inputs.items():
                if name not in registry or not self.check_module_available(name, stage):
                    continue
                values = value if isinstance(value, list) else [value]
                for item in values:
                    if not isinstance(item, dict):
                        raise TypeError(f"Inputs for {name} must be a dict or list of dicts.")
                    if registry is self.query_modules:
                        options = dict(self._query_options[name])
                        variable = options.pop("variable_name")
                        item = {**options, **item, "query_content": item.get(variable, item.get("query_content", ""))}
                    tasks.append(asyncio.create_task(call_hook(getattr(registry[name], method),
                                                               **{**item, "request_id": request_id})))
                    keys.append((name, isinstance(value, list)))
        try:
            results = await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        combined = {}
        for (name, is_list), result in zip(keys, results):
            if is_list:
                combined.setdefault(name, []).append(result)
            else:
                combined[name] = result
        return combined

    async def think(self, request_id="", think_module_names=None, **inputs):
        await self.startup()
        names = think_module_names if think_module_names is not None else list(self.think_modules)
        return await self._parallel({n: inputs.get(n, inputs) for n in names}, request_id,
                                    [(self.think_modules, "async_think")], self.current_stage)

    async def query(self, request_id="", query_module_names=None, **inputs):
        await self.startup()
        names = query_module_names if query_module_names is not None else list(self.query_modules)
        return await self._parallel({n: inputs.get(n, inputs) for n in names}, request_id,
                                    [(self.query_modules, "async_query")], self.current_stage)

    async def reply(self, request_id="", **inputs):
        await self.startup()
        stage = self.current_stage
        if stage not in self.reply_modules:
            raise ValueError(f"No reply module registered for stage {stage!r}.")
        return await self.reply_modules[stage].async_reply(**{**inputs.get(stage, inputs), "request_id": request_id})

    async def evaluate(self, request_id="", **inputs):
        await self.startup()
        return await self._parallel(inputs, request_id, [(self.evaluate_modules, "async_evaluate")], self.current_stage)

    async def inference(self, request_id: str, request_inputs: dict):
        await self.startup()
        store_class = await call_hook(self.set_store_class, request_id=request_id)
        if not isinstance(store_class, type) or not issubclass(store_class, Store):
            raise TypeError("set_store_class() must return a Store subclass.")
        context = InferenceContext(request_id or uuid4().hex, request_inputs, store_class())
        token = current_context.set(context)
        start = time.perf_counter()
        status, error_type = "success", None
        try:
            context.store = await self._invoke("load_store", context)
            if not isinstance(context.store, Store):
                raise TypeError("load_store() must return a Store.")
            context.original_stage = await self._invoke("update_original_chat_stage", context)
            context.current_stage = context.original_stage
            inputs = await self._invoke("gen_think_and_query_inputs", context, current_round_index=0)
            multiple = isinstance(inputs, list)
            rounds = len(inputs) if multiple else 1
            if multiple:
                context.think_results, context.query_results = [], []
            for index in range(rounds):
                if index:
                    inputs = await self._invoke("gen_think_and_query_inputs", context, current_round_index=index)
                if multiple and (not isinstance(inputs, list) or len(inputs) != rounds):
                    raise ValueError("Multi-round hooks must return a list with a consistent round count.")
                current = inputs[index] if multiple else inputs
                if not isinstance(current, dict):
                    raise TypeError("gen_think_and_query_inputs() must return a dict or list of dicts.")
                results = await self._parallel(current, context.request_id,
                                               [(self.think_modules, "async_think"), (self.query_modules, "async_query")],
                                               context.original_stage)
                thoughts = {k: v for k, v in results.items() if k in self.think_modules}
                queries = {k: v for k, v in results.items() if k in self.query_modules}
                if multiple:
                    context.think_results.append(thoughts)
                    context.query_results.append(queries)
                else:
                    context.think_results, context.query_results = thoughts, queries
            context.store = await self._invoke("update_store", context)
            if not isinstance(context.store, Store):
                raise TypeError("update_store() must return a Store.")
            context.current_stage = await self._invoke("update_chat_stage", context)
            reply_inputs = await self._invoke("gen_reply_inputs", context)
            context.reply_results = await self.reply(context.request_id, **reply_inputs) if isinstance(reply_inputs, dict) else reply_inputs
            evaluate_inputs = await self._invoke("gen_evaluate_inputs", context)
            context.evaluate_results = await self.evaluate(context.request_id, **evaluate_inputs) if isinstance(evaluate_inputs, dict) else evaluate_inputs
            return await self._invoke("process_inference_results", context)
        except BaseException as error:
            status = "failed"
            error_type = type(error).__name__
            raise
        finally:
            self.logger.write(request_id=context.request_id, application_name=self.application_name,
                              method="inference", stage=context.current_stage, status=status, error_type=error_type,
                              duration_ms=round((time.perf_counter() - start) * 1000, 3))
            current_context.reset(token)
