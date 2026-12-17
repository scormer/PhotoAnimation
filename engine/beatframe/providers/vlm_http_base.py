"""Vendor-agnostic HTTP Vision-Language Model (VLM) adapter interface.

Allows swapping local OpenAI-compatible servers (vLLM / Ollama / Qwen3-VL) or cloud APIs
(OpenAI, Gemini, Anthropic) behind the VlmGrounder slot without touching planner or UI code.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from beatframe.schema.vision import BBox


@dataclass
class VlmGroundingResult:
    box: BBox | None
    caption: str | None
    confidence: float = 0.0
    raw: dict[str, Any] | None = None


class HttpVlmProvider:
    """OpenAI-compatible chat-completions vision client (works with Ollama, vLLM, OpenAI, Gemini)."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key_env: str = "BEATFRAME_VLM_API_KEY",
        timeout_s: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = os.environ.get(api_key_env, "")
        self.timeout_s = timeout_s

    def ground_main_subject(self, image_path: Path) -> VlmGroundingResult:
        raw_bytes = image_path.read_bytes()
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

        prompt = (
            'Return strict JSON: {"box": [x, y, w, h], "caption": "short description"} '
            "where x,y,w,h are normalized [0,1] coordinates of the main visual subject."
        )
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "temperature": 0.0,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            ],
        }
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=self.timeout_s,
        )
        resp.raise_for_status()
        body = resp.json()
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        bx = parsed.get("box")
        box = (
            BBox(x=float(bx[0]), y=float(bx[1]), w=float(bx[2]), h=float(bx[3]))
            if isinstance(bx, list) and len(bx) == 4
            else None
        )
        return VlmGroundingResult(
            box=box,
            caption=parsed.get("caption"),
            confidence=0.85 if box else 0.0,
            raw=parsed,
        )
