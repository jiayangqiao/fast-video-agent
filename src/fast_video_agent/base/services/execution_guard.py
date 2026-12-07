"""Input provenance and stable operation identities, shared by every tool."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy

from ..types.runtime import RuntimeValidationError


def stable_json(value) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def digest(value) -> str:
    return hashlib.sha256(stable_json(value).encode()).hexdigest()


def normalize_arguments(arguments: dict) -> dict:
    return {
        key: value for key, value in arguments.items() if key not in {"retryTimes", "retry_times"}
    }


def work_keys(name: str, arguments: dict) -> list[str]:
    clean = normalize_arguments(arguments)
    scenes = clean.get("sceneIndexs", clean.get("sceneIndices", clean.get("scene_indices")))
    items = [clean]
    if isinstance(scenes, list) and scenes:
        items = [
            {
                key: [value[index]]
                if isinstance(value, list) and len(value) == len(scenes)
                else value
                for key, value in clean.items()
            }
            for index in range(len(scenes))
        ]
    keys = [digest({"tool": name, "input": item}) for item in items]
    if len(set(keys)) != len(keys):
        raise RuntimeValidationError("A batch contains duplicate scenes and processing arguments")
    return keys


def validate_lineage(arguments: dict, assets: list[dict]) -> list[int]:
    """Unknown external URLs are valid; known generated assets must be ready and match."""
    by_id = {str(asset["id"]): asset for asset in assets}
    parents: set[int] = set()

    def walk(value, inherited_scene=None):
        if isinstance(value, list):
            for child in value:
                walk(child, inherited_scene)
            return
        if not isinstance(value, dict):
            return
        scene = value.get("sceneIndex", value.get("scene_index", inherited_scene))
        scenes = value.get("sceneIndexs", value.get("sceneIndices", value.get("scene_indices")))
        asset_id = value.get("inputAssetId", value.get("input_asset_id"))
        if asset_id is not None:
            if str(asset_id) not in by_id:
                raise RuntimeValidationError("Input asset does not belong to this session")
            parents.add(int(asset_id))
        for key, child in value.items():
            normalized = key.replace("_", "").lower()
            if normalized in {"assetids", "sourceids", "parentassetids"}:
                for item in child if isinstance(child, list) else [child]:
                    if str(item) not in by_id:
                        raise RuntimeValidationError(
                            "Referenced asset does not belong to this session"
                        )
                    parents.add(int(item))
            if re.fullmatch(
                r"(?:(?:input|source)?(?:video|image|audio|subtitle)urls?|(?:input|source)url)",
                normalized,
            ):
                urls = child if isinstance(child, list) else [child]
                if (
                    isinstance(child, list)
                    and isinstance(scenes, list)
                    and len(urls) != len(scenes)
                ):
                    raise RuntimeValidationError(
                        "Scene and input media arrays must have equal lengths"
                    )
                for index, url in enumerate(urls):
                    candidates = [asset for asset in assets if asset.get("url") == url]
                    if asset_id is not None and not isinstance(child, list):
                        if by_id[str(asset_id)].get("url") != url:
                            raise RuntimeValidationError(
                                "Input asset ID and media URL do not match"
                            )
                        candidates = [by_id[str(asset_id)]]
                    expected = (
                        scenes[index] if isinstance(scenes, list) and index < len(scenes) else scene
                    )
                    ready = [asset for asset in candidates if asset["status"] == "ready"]
                    if candidates and not ready:
                        raise RuntimeValidationError("Input media has not completed successfully")
                    known = [
                        asset
                        for asset in ready
                        if asset.get("metadata", {}).get("sceneIndex") is not None
                    ]
                    if (
                        expected is not None
                        and known
                        and not any(asset["metadata"]["sceneIndex"] == expected for asset in known)
                    ):
                        raise RuntimeValidationError("Input media belongs to a different scene")
                    if (
                        expected is None
                        and asset_id is None
                        and len({asset["metadata"]["sceneIndex"] for asset in known}) > 1
                    ):
                        raise RuntimeValidationError(
                            "Ambiguous shared URL: provide sceneIndex or inputAssetId"
                        )
                    parents.update(
                        asset["id"]
                        for asset in ready
                        if expected is None
                        or asset.get("metadata", {}).get("sceneIndex") in (None, expected)
                    )
            if isinstance(child, (dict, list)):
                walk(child, scene)

    walk(arguments)
    return sorted(parents)


V3_EDITABLE = {
    "gen_scripts": {"scriptsRequirements[].prompt"},
    "gen_title_sticker": {"title"},
    "gen_big_character_poster": {"title", "contents[]"},
    "gen_tts_cosyvoice": {"instructText"},
    "image_2_image": {"description"},
    "text_to_video_multi_scenes": {"multi_prompt[].prompt"},
    "add_image_to_video": {"start_time", "animation", "animation_duration"},
    "image_2_video": {"durations[]"},
}
CONFIG_FIELDS = {
    "retryTimes",
    "retry_times",
    "duration",
    "durations",
    "video_width",
    "video_height",
    "bitrate",
    "fps",
    "audioBitrate",
    "videoResolution",
    "charNum",
    "speed",
}


def review_identity(name: str, arguments: dict, version: str):
    editable = V3_EDITABLE.get(name, set()) if version == "V3" else set()

    def prune(value, path=""):
        if isinstance(value, list):
            return [None if f"{path}[]" in editable else prune(item, f"{path}[]") for item in value]
        if isinstance(value, dict):
            output = {}
            for key, item in value.items():
                target = f"{path}.{key}" if path else key
                if target in editable:
                    continue
                preserved = version == "V3" and (
                    (name == "gen_tts_cosyvoice" and target == "speed")
                    or (name == "image_2_video" and target == "durations")
                )
                if key in CONFIG_FIELDS and not preserved:
                    continue
                output[key] = prune(item, target)
            return output
        return value

    return prune(deepcopy(arguments))


def validate_review(originals: list[dict], current: list[dict], version: str) -> None:
    if version == "V2":
        return
    first = [
        (call["name"], review_identity(call["name"], call["arguments"], version))
        for call in originals
    ]
    second = [
        (call["name"], review_identity(call["name"], call["arguments"], version))
        for call in current
    ]
    if version != "V3":
        first, second = sorted(first, key=stable_json), sorted(second, key=stable_json)
    if first != second:
        raise RuntimeValidationError(
            "SKILL review changed protected tool, scene, media or business input fields"
        )


class ExecutionGuard:
    validate_lineage = staticmethod(validate_lineage)
    work_keys = staticmethod(work_keys)
    validate_review = staticmethod(validate_review)
