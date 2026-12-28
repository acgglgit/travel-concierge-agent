"""Lightweight test-only SDK stubs active ONLY when external SDKs are absent.

When ``pydantic``, ``google-adk``, and ``google-genai`` are installed (standard
local venv or GitHub Actions CI), ``install_stubs_if_missing()`` is a complete
no-op and tests execute against the real packages.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import types
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints


def _has_module(name: str) -> bool:
    if name in sys.modules:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def _install_pydantic_stub() -> None:
    if _has_module("pydantic"):
        return

    mod = types.ModuleType("pydantic")

    class ValidationError(ValueError):
        def __init__(self, errors: list[dict[str, Any]]) -> None:
            self._errors = errors
            super().__init__("; ".join(e.get("msg", "validation error") for e in errors))

        def errors(self) -> list[dict[str, Any]]:
            return list(self._errors)

    def ConfigDict(**kwargs: Any) -> dict[str, Any]:
        return dict(kwargs)

    @dataclass
    class _FieldInfo:
        default: Any = ...
        default_factory: Any = None
        min_length: int | None = None
        max_length: int | None = None
        pattern: str | None = None
        ge: float | None = None
        le: float | None = None
        gt: float | None = None
        description: str | None = None

    def Field(
        default: Any = ...,
        *,
        default_factory: Any = None,
        min_length: int | None = None,
        max_length: int | None = None,
        pattern: str | None = None,
        ge: float | None = None,
        le: float | None = None,
        gt: float | None = None,
        description: str | None = None,
    ) -> _FieldInfo:
        return _FieldInfo(
            default=default,
            default_factory=default_factory,
            min_length=min_length,
            max_length=max_length,
            pattern=pattern,
            ge=ge,
            le=le,
            gt=gt,
            description=description,
        )

    def field_validator(*field_names: str, **kwargs: Any) -> Any:
        def decorator(fn: Any) -> Any:
            target = fn.__func__ if isinstance(fn, classmethod) else fn
            target._validator_fields = field_names
            return fn

        return decorator

    def model_validator(**kwargs: Any) -> Any:
        def decorator(fn: Any) -> Any:
            fn._is_model_validator = True
            return fn

        return decorator

    class BaseModel:
        model_config: dict[str, Any] = {}

        def __init__(self, **kwargs: Any) -> None:
            cls = type(self)
            module_ns = sys.modules.get(cls.__module__, None)
            globalns = vars(module_ns) if module_ns is not None else {}
            hints = get_type_hints(cls, globalns=globalns, localns=dict(cls.__dict__))
            errors: list[dict[str, Any]] = []

            if cls.model_config.get("extra") == "forbid":
                for extra_key in kwargs:
                    if extra_key not in hints:
                        errors.append(
                            {
                                "loc": (extra_key,),
                                "msg": f"Extra inputs are not permitted: {extra_key}",
                            }
                        )

            # Collect field validators
            validators: dict[str, list[Any]] = {}
            model_validators: list[Any] = []
            for attr_name in dir(cls):
                raw_attr = cls.__dict__.get(attr_name)
                if isinstance(raw_attr, classmethod) and hasattr(
                    raw_attr.__func__, "_validator_fields"
                ):
                    for fname in raw_attr.__func__._validator_fields:
                        validators.setdefault(fname, []).append(getattr(cls, attr_name))
                elif callable(raw_attr) and getattr(raw_attr, "_is_model_validator", False):
                    model_validators.append(raw_attr)

            for fname, ftype in hints.items():
                if fname == "model_config":
                    continue
                class_val = getattr(cls, fname, ...)
                finfo = class_val if isinstance(class_val, _FieldInfo) else None

                if fname in kwargs:
                    val = kwargs[fname]
                elif finfo is not None:
                    if finfo.default_factory is not None:
                        val = finfo.default_factory()
                    elif finfo.default is not ...:
                        val = finfo.default
                    else:
                        errors.append({"loc": (fname,), "msg": "Field required"})
                        continue
                elif class_val is not ...:
                    val = class_val
                else:
                    errors.append({"loc": (fname,), "msg": "Field required"})
                    continue

                # Type coercion & constraint validation
                val = self._coerce_and_validate(fname, val, ftype, finfo, errors)
                for validator in validators.get(fname, []):
                    try:
                        val = validator(val)
                    except Exception as exc:  # noqa: BLE001
                        errors.append({"loc": (fname,), "msg": str(exc)})
                setattr(self, fname, val)

            if errors:
                raise ValidationError(errors)

            for mv in model_validators:
                try:
                    mv(self)
                except Exception as exc:  # noqa: BLE001
                    raise ValidationError([{"loc": (), "msg": str(exc)}]) from exc

        @staticmethod
        def _coerce_and_validate(
            fname: str, val: Any, ftype: Any, finfo: _FieldInfo | None, errors: list[dict[str, Any]]
        ) -> Any:
            origin = get_origin(ftype)
            args = get_args(ftype)
            allows_none = origin in (Union, types.UnionType) and type(None) in args
            if val is None:
                if allows_none:
                    return None
                errors.append({"loc": (fname,), "msg": "Input cannot be None"})
                return val

            inner_type = ftype
            if allows_none:
                non_none = [a for a in args if a is not type(None)]
                inner_type = non_none[0] if non_none else Any
                origin = get_origin(inner_type)
                args = get_args(inner_type)

            if inner_type is date:
                if isinstance(val, str):
                    try:
                        val = date.fromisoformat(val)
                    except ValueError:
                        errors.append({"loc": (fname,), "msg": "Invalid ISO date"})
                        return val
            elif origin is Literal and val not in args:
                errors.append({"loc": (fname,), "msg": f"Expected one of {args}"})

            if finfo is not None:
                if isinstance(val, str):
                    if finfo.min_length is not None and len(val) < finfo.min_length:
                        errors.append({"loc": (fname,), "msg": f"min_length {finfo.min_length}"})
                    if finfo.max_length is not None and len(val) > finfo.max_length:
                        errors.append({"loc": (fname,), "msg": f"max_length {finfo.max_length}"})
                    if finfo.pattern is not None and not re.match(finfo.pattern, val):
                        errors.append({"loc": (fname,), "msg": f"Pattern mismatch {finfo.pattern}"})
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    if finfo.ge is not None and val < finfo.ge:
                        errors.append({"loc": (fname,), "msg": f"Must be >= {finfo.ge}"})
                    if finfo.le is not None and val > finfo.le:
                        errors.append({"loc": (fname,), "msg": f"Must be <= {finfo.le}"})
                    if finfo.gt is not None and val <= finfo.gt:
                        errors.append({"loc": (fname,), "msg": f"Must be > {finfo.gt}"})
            return val

        def model_dump(self, *, mode: str = "python") -> dict[str, Any]:
            def _serialize(obj: Any) -> Any:
                if isinstance(obj, BaseModel):
                    return obj.model_dump(mode=mode)
                if isinstance(obj, date) and mode == "json":
                    return obj.isoformat()
                if isinstance(obj, list):
                    return [_serialize(item) for item in obj]
                if isinstance(obj, dict):
                    return {k: _serialize(v) for k, v in obj.items()}
                return obj

            return {k: _serialize(v) for k, v in self.__dict__.items()}

        @classmethod
        def model_json_schema(cls) -> dict[str, Any]:
            module_ns = sys.modules.get(cls.__module__, None)
            globalns = vars(module_ns) if module_ns is not None else {}
            hints = get_type_hints(cls, globalns=globalns, localns=dict(cls.__dict__))
            props = {k: {"title": k} for k in hints if k != "model_config"}
            return {
                "title": cls.__name__,
                "type": "object",
                "properties": props,
                "additionalProperties": cls.model_config.get("extra") != "forbid",
            }

    mod.BaseModel = BaseModel  # type: ignore[attr-defined]
    mod.ConfigDict = ConfigDict  # type: ignore[attr-defined]
    mod.Field = Field  # type: ignore[attr-defined]
    mod.ValidationError = ValidationError  # type: ignore[attr-defined]
    mod.field_validator = field_validator  # type: ignore[attr-defined]
    mod.model_validator = model_validator  # type: ignore[attr-defined]
    sys.modules["pydantic"] = mod


def _ensure_package(dotted_name: str) -> types.ModuleType:
    parts = dotted_name.split(".")
    curr = ""
    parent_mod: types.ModuleType | None = None
    for part in parts:
        curr = f"{curr}.{part}" if curr else part
        mod = sys.modules.get(curr)
        if mod is None:
            mod = types.ModuleType(curr)
            mod.__path__ = []  # type: ignore[attr-defined]
            sys.modules[curr] = mod
            if parent_mod is not None:
                setattr(parent_mod, part, mod)
        parent_mod = mod
    assert parent_mod is not None
    return parent_mod


def _install_adk_and_genai_stubs() -> None:
    if not _has_module("google.genai"):
        genai_types = _ensure_package("google.genai.types")

        @dataclass
        class Part:
            text: str | None = None
            function_call: Any = None

        @dataclass
        class Content:
            role: str = "user"
            parts: list[Any] = field(default_factory=list)

        genai_types.Part = Part  # type: ignore[attr-defined]
        genai_types.Content = Content  # type: ignore[attr-defined]

    if _has_module("google.adk"):
        return

    # Base agent hierarchy
    agents_pkg = _ensure_package("google.adk.agents")
    base_agent_mod = _ensure_package("google.adk.agents.base_agent")
    cb_mod = _ensure_package("google.adk.agents.callback_context")
    inv_mod = _ensure_package("google.adk.agents.invocation_context")
    cache_mod = _ensure_package("google.adk.agents.context_cache_config")

    class BaseAgent:
        def __init__(self, *, name: str, description: str = "", sub_agents: list[Any] | None = None, **kwargs: Any) -> None:
            self.name = name
            self.description = description
            self.sub_agents = list(sub_agents or [])
            for k, v in kwargs.items():
                setattr(self, k, v)

    class LlmAgent(BaseAgent):
        def __init__(
            self,
            *,
            name: str,
            model: str = "",
            description: str = "",
            instruction: str = "",
            tools: list[Any] | None = None,
            sub_agents: list[Any] | None = None,
            output_key: str | None = None,
            output_schema: Any = None,
            **kwargs: Any,
        ) -> None:
            super().__init__(name=name, description=description, sub_agents=sub_agents, **kwargs)
            self.model = model
            self.instruction = instruction
            self.tools = list(tools or [])
            self.output_key = output_key
            self.output_schema = output_schema

    class ParallelAgent(BaseAgent):
        pass

    class SequentialAgent(BaseAgent):
        pass

    class LoopAgent(BaseAgent):
        def __init__(self, *, max_iterations: int = 1, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.max_iterations = max_iterations

    @dataclass
    class ContextCacheConfig:
        min_tokens: int = 2048
        ttl_seconds: int = 600
        cache_intervals: int = 5

    class CallbackContext:
        pass

    class InvocationContext:
        pass

    base_agent_mod.BaseAgent = BaseAgent  # type: ignore[attr-defined]
    cb_mod.CallbackContext = CallbackContext  # type: ignore[attr-defined]
    inv_mod.InvocationContext = InvocationContext  # type: ignore[attr-defined]
    cache_mod.ContextCacheConfig = ContextCacheConfig  # type: ignore[attr-defined]
    agents_pkg.BaseAgent = BaseAgent  # type: ignore[attr-defined]
    agents_pkg.LlmAgent = LlmAgent  # type: ignore[attr-defined]
    agents_pkg.ParallelAgent = ParallelAgent  # type: ignore[attr-defined]
    agents_pkg.SequentialAgent = SequentialAgent  # type: ignore[attr-defined]
    agents_pkg.LoopAgent = LoopAgent  # type: ignore[attr-defined]

    # App & configs
    app_mod = _ensure_package("google.adk.apps.app")

    @dataclass
    class EventsCompactionConfig:
        compaction_interval: int = 4
        overlap_size: int = 1

    @dataclass
    class ResumabilityConfig:
        is_resumable: bool = False

    @dataclass
    class App:
        name: str
        root_agent: Any
        plugins: list[Any] = field(default_factory=list)
        events_compaction_config: Any = None
        context_cache_config: Any = None
        resumability_config: Any = None

    app_mod.App = App  # type: ignore[attr-defined]
    app_mod.EventsCompactionConfig = EventsCompactionConfig  # type: ignore[attr-defined]
    app_mod.ResumabilityConfig = ResumabilityConfig  # type: ignore[attr-defined]

    # Events
    events_mod = _ensure_package("google.adk.events")

    @dataclass
    class EventActions:
        escalate: bool = False

    @dataclass
    class Event:
        author: str = ""
        actions: EventActions = field(default_factory=EventActions)
        content: Any = None
        invocation_id: str | None = None

        def is_final_response(self) -> bool:
            return True

    events_mod.Event = Event  # type: ignore[attr-defined]
    events_mod.EventActions = EventActions  # type: ignore[attr-defined]

    # Models
    llm_req_mod = _ensure_package("google.adk.models.llm_request")
    llm_res_mod = _ensure_package("google.adk.models.llm_response")

    @dataclass
    class LlmRequest:
        model: str = "gemini-2.5-flash"
        contents: list[Any] = field(default_factory=list)

    @dataclass
    class LlmResponse:
        content: Any = None
        usage_metadata: Any = None

    llm_req_mod.LlmRequest = LlmRequest  # type: ignore[attr-defined]
    llm_res_mod.LlmResponse = LlmResponse  # type: ignore[attr-defined]

    # Plugins
    plugins_mod = _ensure_package("google.adk.plugins.base_plugin")

    class BasePlugin:
        def __init__(self, name: str) -> None:
            self.name = name

    plugins_mod.BasePlugin = BasePlugin  # type: ignore[attr-defined]

    # Tools
    base_tool_mod = _ensure_package("google.adk.tools.base_tool")
    tool_ctx_mod = _ensure_package("google.adk.tools.tool_context")
    preload_mod = _ensure_package("google.adk.tools.preload_memory_tool")

    @dataclass
    class BaseTool:
        name: str

    class ToolContext:
        pass

    class PreloadMemoryTool:
        name: str = "preload_memory"

    base_tool_mod.BaseTool = BaseTool  # type: ignore[attr-defined]
    tool_ctx_mod.ToolContext = ToolContext  # type: ignore[attr-defined]
    preload_mod.PreloadMemoryTool = PreloadMemoryTool  # type: ignore[attr-defined]

    # Sessions, Memory, Runner
    sessions_mod = _ensure_package("google.adk.sessions")
    memory_mod = _ensure_package("google.adk.memory")
    runners_mod = _ensure_package("google.adk.runners")

    class InMemorySessionService:
        pass

    class DatabaseSessionService:
        def __init__(self, db_url: str) -> None:
            self.db_url = db_url

    class VertexAiSessionService:
        def __init__(self, *, project: str, location: str, agent_engine_id: str) -> None:
            self.project = project
            self.location = location
            self.agent_engine_id = agent_engine_id

    class InMemoryMemoryService:
        async def add_session_to_memory(self, session: Any) -> None:
            return None

    class VertexAiMemoryBankService:
        def __init__(self, *, project: str, location: str, agent_engine_id: str) -> None:
            self.project = project
            self.location = location
            self.agent_engine_id = agent_engine_id

    class Runner:
        def __init__(self, *, app: Any, session_service: Any, memory_service: Any) -> None:
            self.app = app
            self.app_name = app.name
            self.session_service = session_service
            self.memory_service = memory_service

    sessions_mod.InMemorySessionService = InMemorySessionService  # type: ignore[attr-defined]
    sessions_mod.DatabaseSessionService = DatabaseSessionService  # type: ignore[attr-defined]
    sessions_mod.VertexAiSessionService = VertexAiSessionService  # type: ignore[attr-defined]
    memory_mod.InMemoryMemoryService = InMemoryMemoryService  # type: ignore[attr-defined]
    memory_mod.VertexAiMemoryBankService = VertexAiMemoryBankService  # type: ignore[attr-defined]
    runners_mod.Runner = Runner  # type: ignore[attr-defined]


def install_stubs_if_missing() -> None:
    """Install lightweight test stubs ONLY if real dependencies are not installed."""
    _install_pydantic_stub()
    _install_adk_and_genai_stubs()
