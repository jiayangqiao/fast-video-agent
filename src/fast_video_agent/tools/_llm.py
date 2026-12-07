import json

from ._common import operation

STREAM_DEFAULTS = {
    "streamTotalTimeoutMs": 180000,
    "streamIdleTimeoutMs": 90000,
    "streamHardTimeoutMs": 210000,
    "streamMaxChunks": 20000,
    "streamMaxTextChars": 1000000,
}


def template(tool, filename, replacements):
    text = (tool.data_dir / filename).read_text(encoding="utf-8")
    for key, value in replacements.items():
        text = text.replace("${" + key + "}", str(value))
    return text


def json_text(value):
    return json.dumps(value, ensure_ascii=False)


def llm_operation(tool, context, arguments, prompt, postprocess, *, script=False):
    settings = tool.configuration(context)
    fallback = script and arguments.get("retryTimes", 0) >= 1
    model = settings.get("fallback_model_id", settings.get("fallbackModelId")) if fallback else None
    model = model or settings.get(
        "script_model_id" if script else "tool_model_id",
        settings.get("scriptLlmModelId" if script else "toolLlmModelId", ""),
    )
    config = {
        "prompt": prompt,
        "modelId": model,
        "baseURL": settings.get("llm_base_url", settings.get("glmBaseUrl", "")),
        "sessionId": context.session_id,
        **STREAM_DEFAULTS,
        **{
            key: value
            for key, value in settings.get("async_llm_stream_config", {}).items()
            if key in STREAM_DEFAULTS
        },
        "resultPostProcess": postprocess,
    }
    # Secrets are injected by the transport only; this object is persisted in checkpoints.
    return operation(
        tool,
        context,
        arguments,
        config,
        namespace="async_llm_exec",
        service_key="invoke",
        asset_type="text",
        vendor_extras={"__invokerKey": "inline-postprocess"},
        service_type={
            "gen_scripts": "gen_scripts_async",
            "modify_script": "modify_script_async",
            "select_tts": "select_tts_async",
            "select_background_music": "select_background_music_async",
        }[tool.name],
        metadata={"fallback": fallback, "poll_interval_ms": 500},
    )
