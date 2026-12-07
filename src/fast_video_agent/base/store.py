"""Request-local state and freely extensible application stores."""
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any


class Store:
    def __init__(self, **values: Any):
        self.__dict__.update(values)

    def to_dict(self) -> dict[str, Any]:
        return deepcopy(vars(self))

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "Store":
        instance = cls()
        instance.__dict__.update(deepcopy(values))
        return instance


@dataclass
class InferenceContext:
    request_id: str
    inference_inputs: dict[str, Any]
    store: Store
    original_stage: str | None = None
    current_stage: str | None = None
    think_results: Any = field(default_factory=dict)
    query_results: Any = field(default_factory=dict)
    reply_results: Any = None
    evaluate_results: Any = None


current_context: ContextVar[InferenceContext | None] = ContextVar("fast_video_agent_request", default=None)
