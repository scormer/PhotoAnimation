"""Plugin / Strategy Registry with fallback chain resolution, licence gating, and GPU detection."""

from __future__ import annotations

import hashlib
import importlib.metadata
import inspect
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from beatframe.core.config import PipelineConfig, SlotConfig
from beatframe.schema.project import LicenceProfile

logger = logging.getLogger(__name__)

#: Code that runs as a separate program the user installed themselves (e.g. ffmpeg's libx264):
#: it is never linked into or shipped with BeatFrame and its licence does not attach to the
#: output, so the permissive profile allows it. (The gate exists for model weights / libraries.)
GPL_EXTERNAL_TOOL = "GPL (external ffmpeg process)"

PERMISSIVE_LICENCES = frozenset(
    {
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "Unlicense",
        "CC0-1.0",
        "LGPL",
        GPL_EXTERNAL_TOOL,
    }
)


def is_cuda_available() -> bool:
    try:
        import torch  # type: ignore

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def hash_params(params: dict[str, Any]) -> str:
    payload = json.dumps(params, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class ProviderSpec:
    slot: str
    name: str
    factory: Callable[..., Any]
    version: str = "1.0.0"
    licence: str = "MIT"
    requires_gpu: bool = False
    description: str = ""
    availability_check: Callable[[], tuple[bool, str]] | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)

    def is_licence_allowed(self, profile: LicenceProfile) -> bool:
        if profile == LicenceProfile.PERSONAL:
            return True
        return self.licence in PERMISSIVE_LICENCES

    def check_available(self, device: str = "auto") -> tuple[bool, str]:
        if self.requires_gpu and device == "cpu":
            return False, "requires GPU but device is set to cpu"
        if self.requires_gpu and not is_cuda_available():
            return False, "CUDA GPU unavailable"
        if self.availability_check is not None:
            try:
                return self.availability_check()
            except Exception as exc:
                return False, f"availability check failed: {exc}"
        return True, "ok"


@dataclass
class ResolvedProvider:
    slot: str
    spec: ProviderSpec
    instance: Any
    params: dict[str, Any]
    config_hash: str
    fallback_reasons: list[str] = field(default_factory=list)

    def trace_dict(self) -> dict[str, Any]:
        return {
            "provider": self.spec.name,
            "version": self.spec.version,
            "licence": self.spec.licence,
            "config_hash": self.config_hash,
            "fallback_reasons": self.fallback_reasons,
        }


class StageRegistry:
    """Central registry mapping logical slots to swappable AI models and algorithms."""

    def __init__(self) -> None:
        self._slots: dict[str, dict[str, ProviderSpec]] = {}
        self._entry_points_loaded = False

    def register(
        self,
        *,
        slot: str,
        name: str,
        version: str = "1.0.0",
        licence: str = "MIT",
        requires_gpu: bool = False,
        description: str = "",
        availability_check: Callable[[], tuple[bool, str]] | None = None,
        tags: tuple[str, ...] = (),
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator registering a strategy/provider factory under a logical slot."""

        def decorator(cls_or_fn: Callable[..., Any]) -> Callable[..., Any]:
            doc = (cls_or_fn.__doc__ or "").strip()
            resolved_desc = description or (doc.splitlines()[0] if doc else "")
            spec = ProviderSpec(
                slot=slot,
                name=name,
                factory=cls_or_fn,
                version=version,
                licence=licence,
                requires_gpu=requires_gpu,
                description=resolved_desc,
                availability_check=availability_check,
                tags=tags,
            )
            self._slots.setdefault(slot, {})[name] = spec
            return cls_or_fn

        return decorator

    def load_entry_points(self) -> None:
        """Discover external pip-installed plugins under the 'beatframe.plugins' group."""
        if self._entry_points_loaded:
            return
        self._entry_points_loaded = True
        try:
            eps = importlib.metadata.entry_points(group="beatframe.plugins")
            for ep in eps:
                try:
                    loader = ep.load()
                    if callable(loader):
                        loader(self)
                except Exception as exc:
                    logger.warning("Failed to load plugin entry point %s: %s", ep.name, exc)
        except Exception:
            pass

    def list_slots(self) -> dict[str, list[dict[str, Any]]]:
        self.load_entry_points()
        out: dict[str, list[dict[str, Any]]] = {}
        for slot, providers in sorted(self._slots.items()):
            entries = []
            for name, spec in sorted(providers.items()):
                avail, reason = spec.check_available()
                entries.append(
                    {
                        "name": name,
                        "version": spec.version,
                        "licence": spec.licence,
                        "requires_gpu": spec.requires_gpu,
                        "available": avail,
                        "status": reason,
                        "description": spec.description,
                        "tags": list(spec.tags),
                    }
                )
            out[slot] = entries
        return out

    def get_spec(self, slot: str, name: str) -> ProviderSpec:
        self.load_entry_points()
        providers = self._slots.get(slot, {})
        if name not in providers:
            known = sorted(providers.keys())
            raise KeyError(f"Unknown provider '{name}' for slot '{slot}'. Known: {known}")
        return providers[name]

    def resolve(
        self,
        slot: str,
        slot_cfg: SlotConfig,
        *,
        licence_profile: LicenceProfile = LicenceProfile.PERMISSIVE,
        device: str = "auto",
        context: dict[str, Any] | None = None,
    ) -> ResolvedProvider:
        """Resolve the first allowed and available provider in the slot's fallback chain."""
        self.load_entry_points()
        chain = slot_cfg.resolved_chain()
        if not chain:
            raise ValueError(f"No provider configured for slot '{slot}'")

        fallback_reasons: list[str] = []
        for entry in chain:
            name = entry.provider
            if slot not in self._slots or name not in self._slots[slot]:
                fallback_reasons.append(f"{name}: not registered")
                continue

            spec = self._slots[slot][name]
            if not spec.is_licence_allowed(licence_profile):
                fallback_reasons.append(
                    f"{name}: licence '{spec.licence}' blocked by profile '{licence_profile.value}'"
                )
                continue

            ok, reason = spec.check_available(device=device)
            if not ok:
                fallback_reasons.append(f"{name}: unavailable ({reason})")
                continue

            params = entry.params()
            raw_kwargs = {**params, **context} if context else dict(params)
            # Filter kwargs cleanly to what the provider factory accepts (unless **kwargs is present)
            sig = inspect.signature(spec.factory)
            accepts_var_kw = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
            if accepts_var_kw:
                init_kwargs = raw_kwargs
            else:
                accepted = set(sig.parameters.keys())
                init_kwargs = {k: v for k, v in raw_kwargs.items() if k in accepted}

            try:
                instance = spec.factory(**init_kwargs)
            except Exception as exc:
                fallback_reasons.append(f"{name}: init failed ({exc})")
                continue

            return ResolvedProvider(
                slot=slot,
                spec=spec,
                instance=instance,
                params=params,
                config_hash=hash_params(params),
                fallback_reasons=fallback_reasons,
            )

        raise RuntimeError(
            f"All providers failed for slot '{slot}': " + "; ".join(fallback_reasons)
        )

    def resolve_from_config(
        self,
        config: PipelineConfig,
        group: str,
        slot: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> ResolvedProvider:
        slot_cfg = config.slot_config(group, slot)
        return self.resolve(
            slot=slot,
            slot_cfg=slot_cfg,
            licence_profile=config.licence_profile,
            device=config.device,
            context=context,
        )


registry = StageRegistry()
