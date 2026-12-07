from .module import PromptModule, run_sync


class ReplyModule(PromptModule):
    module_type = "reply"

    async def async_reply(self, request_id: str, **kwargs):
        return await self.execute(request_id, **kwargs)

    def reply(self, request_id: str, **kwargs):
        return run_sync(self.async_reply(request_id, **kwargs))
