"""Delayed HTTP requests backed by the application's persistent scheduler."""
from .http import HttpInterface
from .module import call_hook
from .store import Store


class HttpBackendInterface(HttpInterface):
    def set_store_class(self):
        return Store

    def set_request_execution_delay(self, req, store, scheduler):
        return 0

    def set_task_id(self, req, store, scheduler):
        return req.get("task_id")

    def update_scheduler(self, req, store, scheduler):
        return scheduler

    async def mount(self, app):
        if self._mounted:
            return
        scheduler = self.chat_application.scheduler
        if scheduler is None:
            raise ValueError("HttpBackendInterface requires an application scheduler.")
        self._handler_name = f"http:{self.path}"

        async def execute(payload: dict):
            return await super(HttpBackendInterface, self).handle_request(payload["request_id"], payload["request"])

        scheduler.register(self._handler_name, execute)
        await super().mount(app)

    async def handle_request(self, request_id: str, req: dict):
        scheduler = self.chat_application.scheduler
        store_class = await call_hook(self.set_store_class)
        store = store_class() if store_class else None
        arguments = dict(req=req, store=store, scheduler=scheduler)
        delay = await call_hook(self.set_request_execution_delay, **arguments)
        if not isinstance(delay, (int, float)) or delay < 0:
            raise ValueError("Request delay must be a nonnegative number of seconds.")
        task_id = await call_hook(self.set_task_id, **arguments)
        task = await scheduler.submit(self._handler_name, {"request_id": request_id, "request": req},
                                      task_id=task_id, delay_seconds=delay, replace_pending=True)
        await call_hook(self.update_scheduler, **arguments)
        return task
