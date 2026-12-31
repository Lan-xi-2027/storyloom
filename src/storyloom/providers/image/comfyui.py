"""ComfyUI API provider with data-driven workflow bindings.

Existing ComfyUI workflows can be used as they are:

* API format JSON (node ids as keys) and the normal UI format JSON exported
  from the ComfyUI editor (``nodes`` / ``links``) are both accepted. UI
  workflows are converted through the server's ``/object_info`` definitions.
* Prompt, negative prompt, seed, size and sampler fields are detected
  automatically from common nodes, so a workflow does not have to be rebuilt
  for StoryLoom. Explicit ``bindings`` still override the detected ones.
* When the workflow still contains a placeholder checkpoint (``YOUR_MODEL``)
  the first checkpoint installed on the server is used, or ``image.model``.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import random
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode
from uuid import uuid4

import httpx

from storyloom.config import ImageConfig, StoryConfig, resolve_workflow_path
from storyloom.providers.base import ImageProvider
from storyloom.providers.errors import ProviderFailure, check_response, map_network_error

TEXT_FIELDS = ("text", "prompt", "text_g", "text_l", "clip_l", "clip_g", "t5xxl", "value")
TEXT_CONNECTION_FIELDS = (
    "conditioning",
    "conditioning_1",
    "conditioning_2",
    "conditioning_to",
    "conditioning_from",
)
NEGATIVE_HINTS = (
    "worst",
    "bad",
    "low quality",
    "lowres",
    "watermark",
    "blurry",
    "deformed",
    "ugly",
    "extra fingers",
    "negative",
    "text,",
)
PLACEHOLDER_CHECKPOINTS = re.compile(
    r"^(your[_-]?|put.*here|placeholder|checkpoint[_-]?name|example)", re.IGNORECASE
)
CONTROL_VALUES = {"fixed", "increment", "decrement", "randomize"}
SKIPPED_UI_TYPES = {"Note", "MarkdownNote", "Reroute"}


class WorkflowError(ValueError):
    pass


def inject_bindings(
    workflow: dict[str, Any], bindings: dict[str, str], values: dict[str, Any]
) -> dict[str, Any]:
    result = copy.deepcopy(workflow)
    for name, binding in bindings.items():
        if name not in values:
            continue
        if "." not in binding:
            raise WorkflowError(f"Binding {name!r} must use NODE_ID.INPUT_NAME format.")
        node_id, input_name = binding.split(".", 1)
        if node_id not in result:
            raise WorkflowError(f"Binding {name!r} references missing node {node_id!r}.")
        node = result[node_id]
        if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
            raise WorkflowError(f"Node {node_id!r} has no valid inputs object.")
        if input_name not in node["inputs"]:
            raise WorkflowError(
                f"Binding {name!r} references missing input {input_name!r} on node {node_id!r}."
            )
        node["inputs"][input_name] = values[name]
    return result


def _iter_nodes(workflow: dict[str, Any]):
    for node_id, node in workflow.items():
        if isinstance(node, dict) and isinstance(node.get("inputs"), dict):
            yield str(node_id), node


def _is_link(value: Any) -> bool:
    return (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and isinstance(value[0], (str, int))
        and not isinstance(value[0], bool)
        and isinstance(value[1], int)
    )


def _link_node(value: Any) -> str | None:
    return str(value[0]) if _is_link(value) else None


def _class_type(node: dict[str, Any]) -> str:
    return str(node.get("class_type") or "")


def _text_field(node: dict[str, Any]) -> str | None:
    inputs = node.get("inputs") or {}
    for name in TEXT_FIELDS:
        value = inputs.get(name)
        if name != "value" and isinstance(value, str):
            return name
    # "value" is a generic name; only treat it as prompt text when it is the
    # node's only meaningful text input (string literal nodes).
    value = inputs.get("value")
    if isinstance(value, str) and "text" not in inputs and "prompt" not in inputs:
        return "value"
    return None


def _looks_negative(text: str) -> bool:
    lowered = text.lower()
    return any(hint in lowered for hint in NEGATIVE_HINTS)


def _trace_text(
    workflow: dict[str, Any], node_id: str, role: str, visited: set[str]
) -> tuple[str, str] | None:
    if node_id in visited:
        return None
    visited.add(node_id)
    node = workflow.get(node_id)
    if not isinstance(node, dict):
        return None
    inputs = node.get("inputs") or {}
    field = _text_field(node)
    if field:
        return node_id, field
    candidates = [role, *TEXT_CONNECTION_FIELDS, "positive", "negative"]
    for name in candidates:
        source = _link_node(inputs.get(name))
        if source:
            found = _trace_text(workflow, source, role, visited)
            if found:
                return found
    for name, value in inputs.items():
        if name in candidates:
            continue
        source = _link_node(value)
        if source:
            found = _trace_text(workflow, source, role, visited)
            if found:
                return found
    return None


def _is_sampler(node: dict[str, Any]) -> bool:
    inputs = node.get("inputs") or {}
    if "positive" in inputs or "guider" in inputs:
        return True
    if "latent_image" in inputs and any("seed" in name.lower() for name in inputs):
        return True
    cls = _class_type(node).lower()
    return "sampler" in cls and bool({"latent_image", "positive", "noise"} & set(inputs))


def _sampler_role_binding(workflow: dict[str, Any], node: dict[str, Any], role: str) -> str | None:
    inputs = node.get("inputs") or {}
    keys = [role, "conditioning"] if role == "positive" else [role]
    for key in keys:
        source = _link_node(inputs.get(key))
        if source:
            found = _trace_text(workflow, source, role, set())
            if found:
                return f"{found[0]}.{found[1]}"
    # SamplerCustomAdvanced-style nodes carry the guidance through "guider".
    guider = workflow.get(_link_node(inputs.get("guider")) or "")
    if isinstance(guider, dict):
        guider_inputs = guider.get("inputs") or {}
        if role == "positive":
            source = _link_node(guider_inputs.get("positive")) or _link_node(
                guider_inputs.get("conditioning")
            )
        else:
            source = _link_node(guider_inputs.get("negative"))
        if source:
            found = _trace_text(workflow, source, role, set())
            if found:
                return f"{found[0]}.{found[1]}"
    return None


def _seed_binding(
    workflow: dict[str, Any], node_id: str, node: dict[str, Any], visited: set[str] | None = None
) -> str | None:
    visited = visited or set()
    if node_id in visited:
        return None
    visited.add(node_id)
    inputs = node.get("inputs") or {}
    for name, value in inputs.items():
        if "seed" in name.lower() and not _is_link(value):
            return f"{node_id}.{name}"
    for name, value in inputs.items():
        if "seed" in name.lower():
            source = _link_node(value)
            if source:
                source_node = workflow.get(source)
                if isinstance(source_node, dict):
                    found = _seed_binding(workflow, source, source_node, visited)
                    if found:
                        return found
    return None


def _has_size(node: dict[str, Any]) -> bool:
    inputs = node.get("inputs") or {}
    width = inputs.get("width")
    height = inputs.get("height")
    return (
        isinstance(width, (int, float))
        and not isinstance(width, bool)
        and isinstance(height, (int, float))
        and not isinstance(height, bool)
    )


def _latent_size(workflow: dict[str, Any], sampler: dict[str, Any]) -> str | None:
    inputs = sampler.get("inputs") or {}
    source = _link_node(inputs.get("latent_image"))
    seen: set[str] = set()
    while source and source not in seen:
        seen.add(source)
        node = workflow.get(source)
        if not isinstance(node, dict):
            break
        if _has_size(node):
            return source
        node_inputs = node.get("inputs") or {}
        next_source = None
        for name in ("latents", "latent_image", "samples", "latent"):
            next_source = _link_node(node_inputs.get(name))
            if next_source:
                break
        if next_source is None:
            for value in node_inputs.values():
                next_source = _link_node(value)
                if next_source:
                    break
        source = next_source
    return None


def autodetect_bindings(workflow: dict[str, Any]) -> dict[str, str]:
    """Detect StoryLoom's prompt/seed/size bindings from common workflow nodes."""
    nodes = dict(_iter_nodes(workflow))
    found: dict[str, str] = {}

    for node_id, node in nodes.items():
        if not _is_sampler(node):
            continue
        if "positive" not in found:
            binding = _sampler_role_binding(workflow, node, "positive")
            if binding:
                found["positive"] = binding
        if "negative" not in found:
            binding = _sampler_role_binding(workflow, node, "negative")
            if binding:
                found["negative"] = binding
        if "seed" not in found:
            binding = _seed_binding(workflow, node_id, node)
            if binding:
                found["seed"] = binding
        if "width" not in found or "height" not in found:
            latent = _latent_size(workflow, node)
            if latent:
                found.setdefault("width", f"{latent}.width")
                found.setdefault("height", f"{latent}.height")
        inputs = node.get("inputs") or {}
        for name in ("steps", "cfg"):
            value = inputs.get(name)
            if (
                name not in found
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
            ):
                found[name] = f"{node_id}.{name}"
        if "sampler_name" not in found and isinstance(inputs.get("sampler_name"), str):
            found["sampler_name"] = f"{node_id}.sampler_name"

    # Fallbacks for workflows without a recognisable sampler node.
    text_nodes: list[tuple[str, str, str]] = []
    for node_id, node in nodes.items():
        field = _text_field(node)
        if field:
            text_nodes.append((node_id, field, str((node.get("inputs") or {}).get(field) or "")))
    positive_node = found.get("positive", "").split(".")[0]
    if "negative" not in found:
        candidates = [item for item in text_nodes if _looks_negative(item[2])]
        candidates = [item for item in candidates if item[0] != positive_node]
        if candidates:
            found["negative"] = f"{candidates[0][0]}.{candidates[0][1]}"
        elif not positive_node and len(text_nodes) >= 2:
            positive_id = found.get("positive", "").split(".")[0]
            other = next((item for item in text_nodes if item[0] != positive_id), None)
            if other:
                found["negative"] = f"{other[0]}.{other[1]}"
    if "positive" not in found and text_nodes:
        positives = [item for item in text_nodes if not _looks_negative(item[2])]
        chosen = positives[0] if positives else text_nodes[0]
        found["positive"] = f"{chosen[0]}.{chosen[1]}"

    if "seed" not in found:
        for node_id, node in nodes.items():
            binding = _seed_binding(workflow, node_id, node)
            if binding:
                found["seed"] = binding
                break

    if "width" not in found or "height" not in found:
        size_nodes = [(node_id, node) for node_id, node in nodes.items() if _has_size(node)]
        preferred = [
            item for item in size_nodes if _class_type(item[1]).lower().startswith("empty")
        ] or size_nodes
        if preferred:
            size_id = preferred[0][0]
            found.setdefault("width", f"{size_id}.width")
            found.setdefault("height", f"{size_id}.height")

    return found


def resolve_bindings(workflow: dict[str, Any], configured: dict[str, str] | None) -> dict[str, str]:
    """Merge explicit bindings (when valid) over the auto-detected ones."""
    resolved = autodetect_bindings(workflow)
    for name, target in (configured or {}).items():
        if not isinstance(target, str) or "." not in target:
            continue
        node_id, input_name = target.split(".", 1)
        node = workflow.get(node_id)
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if isinstance(inputs, dict) and input_name in inputs:
            resolved[name] = target
    return resolved


def _looks_like_api_workflow(data: dict[str, Any]) -> bool:
    return bool(data) and all(
        isinstance(value, dict) and isinstance(value.get("inputs"), dict) for value in data.values()
    )


def _widget_inputs(info: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    specs: list[tuple[str, dict[str, Any]]] = []
    sections = info.get("input") or {}
    for section in ("required", "optional"):
        for name, spec in (sections.get(section) or {}).items():
            if not isinstance(spec, (list, tuple)) or not spec:
                continue
            kind = spec[0]
            options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            if options.get("forceInput"):
                continue
            is_widget = (
                isinstance(kind, str) and kind in {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}
            ) or isinstance(kind, list)
            if is_widget:
                specs.append((name, options))
    return specs


def convert_ui_workflow(ui: dict[str, Any], object_info: dict[str, Any]) -> dict[str, Any]:
    """Convert a ComfyUI editor (UI format) workflow into the API prompt format."""
    links: dict[Any, tuple[Any, Any]] = {}
    for link in ui.get("links") or []:
        if isinstance(link, dict):
            links[link.get("id")] = (link.get("origin_id"), link.get("origin_slot"))
        elif isinstance(link, (list, tuple)) and len(link) >= 5:
            links[link[0]] = (link[1], link[2])
    result: dict[str, Any] = {}
    for node in ui.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        class_type = node.get("type") or node.get("class_type")
        node_id = node.get("id")
        if not class_type or node_id is None:
            continue
        class_name = str(class_type)
        if class_name in SKIPPED_UI_TYPES or class_name.startswith("PrimitiveNode"):
            continue
        if node.get("mode") in (2, 4):
            continue
        info = object_info.get(class_name)
        if not isinstance(info, dict):
            raise WorkflowError(
                f"Workflow node type {class_name!r} is not installed on the ComfyUI server."
            )
        link_inputs: dict[str, Any] = {}
        for socket in node.get("inputs") or []:
            if not isinstance(socket, dict):
                continue
            name = socket.get("name")
            link_id = socket.get("link")
            if name and link_id is not None and link_id in links:
                origin_id, origin_slot = links[link_id]
                if origin_id is not None:
                    link_inputs[name] = [str(origin_id), int(origin_slot or 0)]
        inputs: dict[str, Any] = {}
        widgets = node.get("widgets_values")
        if isinstance(widgets, dict):
            for name, value in widgets.items():
                if name not in link_inputs:
                    inputs[name] = value
        elif isinstance(widgets, list):
            position = 0
            for name, options in _widget_inputs(info):
                if position >= len(widgets):
                    break
                value = widgets[position]
                position += 1
                if (
                    (options.get("control_after_generate") or name in {"seed", "noise_seed"})
                    and position < len(widgets)
                    and isinstance(widgets[position], str)
                    and widgets[position] in CONTROL_VALUES
                ):
                    position += 1
                if name not in link_inputs:
                    inputs[name] = value
        inputs.update(link_inputs)
        result[str(node_id)] = {"class_type": class_name, "inputs": inputs}
    if not result:
        raise WorkflowError("No executable nodes were found in the workflow.")
    return result


def _checkpoint_targets(workflow: dict[str, Any]) -> list[tuple[str, str]]:
    targets = []
    for node_id, node in _iter_nodes(workflow):
        value = (node.get("inputs") or {}).get("ckpt_name")
        if isinstance(value, str):
            targets.append((node_id, value))
    return targets


def _is_placeholder_checkpoint(value: str) -> bool:
    return not value.strip() or bool(PLACEHOLDER_CHECKPOINTS.match(value.strip()))


class ComfyUIProvider(ImageProvider):
    def __init__(self, config: ImageConfig, story_config: StoryConfig):
        self.config = config
        self.story_config = story_config
        prefix = config.api_prefix.strip("/")
        self.base_url = config.base_url.rstrip("/") + (f"/{prefix}" if prefix else "")
        self._object_info: dict[str, Any] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url, timeout=httpx.Timeout(self.config.timeout_seconds)
        )

    async def health(self) -> dict[str, Any]:
        try:
            async with self._client() as client:
                response = await client.get("/system_stats")
                check_response(response)
            info: dict[str, Any] = {"ok": True, "provider": "comfyui"}
            try:
                workflow = self.workflow()
                if _looks_like_api_workflow(workflow):
                    bindings = resolve_bindings(workflow, self.config.bindings)
                    info["bindings"] = bindings
                    if "positive" not in bindings:
                        info["detail"] = "No prompt node was detected in the workflow."
            except WorkflowError as exc:
                return {"ok": False, "kind": "workflow", "status": None, "detail": str(exc)}
            return info
        except Exception as exc:
            failure = exc if isinstance(exc, ProviderFailure) else map_network_error(exc)
            return {
                "ok": False,
                "kind": failure.kind,
                "status": failure.status,
                "detail": failure.detail,
            }

    def workflow(self) -> dict[str, Any]:
        path = resolve_workflow_path(self.story_config)
        if not path.is_file():
            raise WorkflowError(f"Workflow file does not exist: {path.name}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkflowError(f"Cannot read workflow: {exc}") from exc
        if not isinstance(data, dict):
            raise WorkflowError("A ComfyUI workflow must be a JSON object.")
        return data

    async def _load_object_info(
        self, client: httpx.AsyncClient, ui: dict[str, Any]
    ) -> dict[str, Any]:
        classes: list[str] = []
        for node in ui.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            class_name = node.get("type")
            if not class_name or str(class_name) in SKIPPED_UI_TYPES:
                continue
            if str(class_name).startswith("PrimitiveNode"):
                continue
            if str(class_name) not in classes:
                classes.append(str(class_name))
        for class_name in classes:
            if class_name in self._object_info:
                continue
            try:
                response = await client.get(f"/object_info/{quote(class_name)}")
                check_response(response)
                payload = response.json()
            except ProviderFailure:
                raise
            except Exception as exc:
                raise WorkflowError(
                    f"Cannot read node definitions from the ComfyUI server: {class_name}"
                ) from exc
            if isinstance(payload, dict):
                if class_name in payload and isinstance(payload[class_name], dict):
                    self._object_info[class_name] = payload[class_name]
                else:
                    self._object_info.update(
                        {key: value for key, value in payload.items() if isinstance(value, dict)}
                    )
        return {name: self._object_info[name] for name in classes if name in self._object_info}

    async def _api_workflow(self, client: httpx.AsyncClient) -> dict[str, Any]:
        data = self.workflow()
        if _looks_like_api_workflow(data):
            return data
        if isinstance(data.get("nodes"), list):
            object_info = await self._load_object_info(client, data)
            return convert_ui_workflow(data, object_info)
        raise WorkflowError(
            "ComfyUI workflow must be API format (keyed by node id) or a UI workflow "
            "with nodes and links."
        )

    async def _available_checkpoints(self, client: httpx.AsyncClient) -> list[str] | None:
        """Return installed checkpoints, or None when the server does not expose them."""
        try:
            response = await client.get("/models/checkpoints")
            if not response.is_error:
                data = response.json()
                if isinstance(data, list):
                    return [str(item) for item in data if item]
        except Exception:
            pass
        try:
            response = await client.get("/object_info/CheckpointLoaderSimple")
            if not response.is_error:
                payload = response.json()
                info = payload.get("CheckpointLoaderSimple") if isinstance(payload, dict) else None
                options = (((info or {}).get("input") or {}).get("required") or {}).get(
                    "ckpt_name"
                ) or []
                if options and isinstance(options[0], list):
                    return [str(item) for item in options[0]]
        except Exception:
            pass
        return None

    async def _apply_checkpoint(
        self, client: httpx.AsyncClient, workflow: dict[str, Any]
    ) -> str | None:
        targets = _checkpoint_targets(workflow)
        if not targets:
            return None
        configured = self.config.model.strip()
        if configured:
            for node_id, _value in targets:
                workflow[node_id]["inputs"]["ckpt_name"] = configured
            return configured
        if any(_is_placeholder_checkpoint(value) for _node_id, value in targets):
            available = await self._available_checkpoints(client)
            if available is None:
                # The server does not expose a model list; leave the placeholder
                # untouched so ComfyUI reports the exact missing checkpoint.
                return None
            if not available:
                raise WorkflowError(
                    "No checkpoint found on the ComfyUI server. Load a model "
                    "(checkpoints folder) or set image.model."
                )
            chosen = available[0]
            for node_id, value in targets:
                if _is_placeholder_checkpoint(value):
                    workflow[node_id]["inputs"]["ckpt_name"] = chosen
            return chosen
        return None

    async def generate(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            seed = int(request.get("seed", -1))
        except (TypeError, ValueError):
            seed = -1
        if seed < 0:
            seed = random.SystemRandom().randrange(0, 2**32)
        values: dict[str, Any] = {
            "positive": request["positive"],
            "negative": request.get("negative", ""),
            "seed": seed,
            "width": int(request.get("width", 1024)),
            "height": int(request.get("height", 1024)),
        }
        for key in ("steps", "cfg", "sampler_name"):
            if request.get(key) is not None:
                values[key] = request[key]
        if request.get("sampler") is not None and "sampler_name" not in values:
            values["sampler_name"] = request["sampler"]
        client_id = str(request.get("client_id") or uuid4())
        try:
            async with self._client() as client:
                workflow = await self._api_workflow(client)
                bindings = resolve_bindings(workflow, self.config.bindings)
                if "positive" not in bindings:
                    raise WorkflowError(
                        "Cannot detect the prompt node in this workflow. Set "
                        '[image.bindings] positive = "NODE.INPUT".'
                    )
                model_used = await self._apply_checkpoint(client, workflow)
                workflow = inject_bindings(workflow, bindings, values)
                response = await client.post(
                    "/prompt", json={"prompt": workflow, "client_id": client_id}
                )
                check_response(response)
                data = response.json()
                if not isinstance(data, dict):
                    raise ProviderFailure("response")
                if data.get("error") or data.get("node_errors"):
                    raise ProviderFailure("response", detail=self._prompt_error(data))
                prompt_id = data.get("prompt_id")
                if not prompt_id:
                    raise ProviderFailure("response")
                history = await self._wait_for_history(client, str(prompt_id))
                return await self._collect_images(
                    client,
                    history,
                    str(prompt_id),
                    seed,
                    model_used or self.config.model or "comfyui-workflow",
                )
        except (ProviderFailure, WorkflowError):
            raise
        except Exception as exc:
            raise map_network_error(exc) from exc

    @staticmethod
    def _prompt_error(data: dict[str, Any]) -> str:
        error = data.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or error.get("type") or "").strip()
            return (
                f"ComfyUI rejected the workflow: {message[:300]}"
                if message
                else ("ComfyUI rejected the workflow.")
            )
        if isinstance(error, str) and error.strip():
            return f"ComfyUI rejected the workflow: {error.strip()[:300]}"
        node_errors = data.get("node_errors")
        if isinstance(node_errors, dict) and node_errors:
            return f"ComfyUI node errors: {', '.join(str(k) for k in node_errors)[:300]}"
        return "ComfyUI rejected the workflow."

    async def _collect_images(
        self,
        client: httpx.AsyncClient,
        history: dict[str, Any],
        prompt_id: str,
        seed: int,
        model: str,
    ) -> list[dict[str, Any]]:
        entry = history.get(prompt_id, history)
        outputs = entry.get("outputs", {}) if isinstance(entry, dict) else {}
        images: list[dict[str, Any]] = []
        for node in outputs.values() if isinstance(outputs, dict) else []:
            if not isinstance(node, dict):
                continue
            for image in node.get("images", []) or []:
                if isinstance(image, dict) and image.get("filename"):
                    images.append(image)
        preferred = [image for image in images if image.get("type", "output") == "output"]
        results = []
        for image in preferred or images:
            query = urlencode(
                {
                    "filename": image["filename"],
                    "subfolder": image.get("subfolder", ""),
                    "type": image.get("type", "output"),
                }
            )
            image_response = await client.get(f"/view?{query}")
            check_response(image_response)
            results.append(
                {
                    "filename": Path(image["filename"]).name,
                    "content": base64.b64encode(image_response.content).decode(),
                    "seed": seed,
                    "model": model,
                }
            )
        if not results:
            raise ProviderFailure("response")
        return results

    async def _wait_for_history(self, client: httpx.AsyncClient, prompt_id: str) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.timeout_seconds
        while loop.time() < deadline:
            response = await client.get(f"/history/{prompt_id}")
            check_response(response)
            data = response.json()
            if isinstance(data, dict) and data:
                entry = data.get(prompt_id)
                if entry is None and "outputs" in data:
                    entry = data
                if isinstance(entry, dict):
                    status = entry.get("status") or {}
                    if isinstance(status, dict) and status.get("status_str") == "error":
                        raise ProviderFailure("response", detail="ComfyUI execution failed.")
                    if entry.get("outputs") or (
                        isinstance(status, dict) and status.get("completed")
                    ):
                        return data
            await asyncio.sleep(0.5)
        raise ProviderFailure("timeout")
