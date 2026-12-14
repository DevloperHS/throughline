"""Typed loader for `config/providers.toml`."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "providers.toml"


@dataclass(frozen=True)
class ModelConfig:
    name: str
    provider: str
    rpm: int
    tpm: int
    rpd: int
    role: str = ""
    thinking: dict[str, Any] | None = None
    note: str = ""


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    api_key_env: str
    base_url: str
    daily_reset_tz: str = "America/Los_Angeles"


@dataclass(frozen=True)
class LLMConfig:
    providers: dict[str, ProviderConfig]
    models: dict[str, ModelConfig]
    roles: dict[str, list[str]]
    pinned_model: str
    root: Path = field(default=REPO_ROOT)

    def model(self, name: str) -> ModelConfig:
        try:
            return self.models[name]
        except KeyError:
            raise ValueError(f"unknown model: {name}") from None

    def chain(self, role: str) -> list[str]:
        try:
            return list(self.roles[role])
        except KeyError:
            raise ValueError(f"unknown role: {role}") from None


def load_config(path: Path | str | None = None) -> LLMConfig:
    cfg_path = Path(path) if path else DEFAULT_CONFIG_PATH
    with cfg_path.open("rb") as fh:
        raw = tomllib.load(fh)

    providers: dict[str, ProviderConfig] = {}
    models: dict[str, ModelConfig] = {}
    for pname, pdata in raw.get("provider", {}).items():
        providers[pname] = ProviderConfig(
            name=pname,
            api_key_env=pdata["api_key_env"],
            base_url=pdata["base_url"],
            daily_reset_tz=pdata.get("daily_reset_tz", "America/Los_Angeles"),
        )
        for mname, mdata in pdata.get("models", {}).items():
            models[mname] = ModelConfig(
                name=mname,
                provider=pname,
                rpm=int(mdata["rpm"]),
                tpm=int(mdata["tpm"]),
                rpd=int(mdata["rpd"]),
                role=mdata.get("role", ""),
                thinking=dict(mdata["thinking"]) if "thinking" in mdata else None,
                note=mdata.get("note", ""),
            )

    roles = {name: list(chain) for name, chain in raw.get("roles", {}).items()}
    for role, chain in roles.items():
        for m in chain:
            if m not in models:
                raise ValueError(f"role {role!r} lists unknown model {m!r}")
    pinned = raw.get("eval", {}).get("pinned_model", "")
    if pinned not in models:
        raise ValueError(f"eval.pinned_model {pinned!r} is not a configured model")
    return LLMConfig(providers, models, roles, pinned, root=cfg_path.resolve().parents[1])
