"""ComfyUI API provider with data-driven workflow bindings."""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import httpx

from storyloom.config import ImageConfig, StoryConfig, resolve_workflow_path
from storyloom.providers.base import ImageProvider
from storyloom.providers.errors import ProviderFailure, check_response, map_network_error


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


class ComfyUIProvider(ImageProvider):
    def __init__(self, config: ImageConfig, story_config: StoryConfig):
        self.config = config
        self.story_config = story_config
        prefix = config.api_prefix.strip("/")
        self.base_url = config.base_url.rstrip("/") + (f"/{prefix}" if prefix else "")

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url, timeout=httpx.Timeout(self.config.timeout_seconds)
        )

    async def health(self) -> dict[str, Any]:
        try:
            async with self._client() as client:
                response = await client.get("/system_stats")
                check_response(response)
            return {"ok": True, "provider": "comfyui"}
        except Exception as exc:
            failure = exc if isinstance(exc, ProviderFailure) else map_network_error(exc)
            return {"ok": False, "kind": failure.kind, "status": failure.status}

    def workflow(self) -> dict[str, Any]:
        path = resolve_workflow_path(self.story_config)
        if not path.is_file():
            raise WorkflowError(f"Workflow file does not exist: {path.name}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkflowError(f"Cannot read workflow: {exc}") from exc
        if not isinstance(data, dict):
            raise WorkflowError("A ComfyUI API workflow must be a JSON object keyed by node id.")
        return data

    async def generate(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        values = {
            "positive": request["positive"],
            "negative": request.get("negative", ""),
            "seed": request.get("seed", 0),
            "width": request.get("width", 1024),
            "height": request.get("height", 1024),
        }
        workflow = inject_bindings(self.workflow(), self.config.bindings, values)
        client_id = str(request.get("client_id") or uuid4())
        try:
            async with self._client() as client:
                response = await client.post(
                    "/prompt", json={"prompt": workflow, "client_id": client_id}
                )
                check_response(response)
                prompt_id = response.json().get("prompt_id")
                if not prompt_id:
                    raise ProviderFailure("response")
                history = await self._wait_for_history(client, str(prompt_id))
                outputs = history.get(str(prompt_id), history).get("outputs", {})
                results = []
                for node in outputs.values():
                    for image in node.get("images", []):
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
                                "content": __import__("base64")
                                .b64encode(image_response.content)
                                .decode(),
                                "seed": values["seed"],
                                "model": "comfyui-workflow",
                            }
                        )
                if not results:
                    raise ProviderFailure("response")
                return results
        except Exception as exc:
            raise exc if isinstance(exc, ProviderFailure) else map_network_error(exc) from exc

    async def _wait_for_history(self, client: httpx.AsyncClient, prompt_id: str) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.timeout_seconds
        while loop.time() < deadline:
            response = await client.get(f"/history/{prompt_id}")
            check_response(response)
            data = response.json()
            if data:
                entry = data.get(prompt_id, data)
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ProviderFailure("response")
                if entry.get("outputs") or status.get("completed"):
                    return data
            await asyncio.sleep(0.5)
        raise ProviderFailure("timeout")
