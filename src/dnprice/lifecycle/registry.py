"""Local model registry (plan 7.1), standard library only so the API can read it.

Layout under the models directory (default `data/models/`, override with DNPRICE_MODELS_DIR):

    registry.json            {"champion": version|null, "challenger": version|null,
                              "shadow": {"version", "started"}|null, "history": [records]}
    <version>/model.joblib   the fitted model bundle (written by `python -m dnprice.ml.fit`)
    <version>/meta.json      model_version, feature_set, trained_at, git_sha, data_hash,
                             mdape, ppe20, coverage90, conformal_halfwidth_log, ...
    <version>/gate_predictions.jsonl.gz   per-row predictions on the gate window

`champion` is the alias the API serves. Moving it is the only way to promote or roll back.
Every change appends a record to `history`, so decisions and their evidence are kept.
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_MODELS = Path("data/models")
ENV_VAR = "DNPRICE_MODELS_DIR"
REGISTRY_FILE = "registry.json"
META_FILE = "meta.json"
MODEL_FILE = "model.joblib"
GATE_FILE = "gate_predictions.jsonl.gz"


class RegistryError(ValueError):
    """A registry operation that cannot be done (unknown version, nothing to roll back, ...)."""


def models_dir(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    env = os.environ.get(ENV_VAR)
    return Path(env) if env else DEFAULT_MODELS


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _empty() -> dict[str, Any]:
    return {"champion": None, "challenger": None, "shadow": None, "history": []}


def load(root: Path) -> dict[str, Any]:
    path = root / REGISTRY_FILE
    if not path.exists():
        return _empty()
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return {**_empty(), **data}


def save(root: Path, reg: dict[str, Any]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".{REGISTRY_FILE}.tmp"
    tmp.write_text(json.dumps(reg, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, root / REGISTRY_FILE)


def read_meta(root: Path, version: str) -> dict[str, Any]:
    path = root / version / META_FILE
    if not path.exists():
        raise RegistryError(f"unknown version {version!r}: no {path}")
    meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return meta


def register_challenger(root: Path, version: str) -> dict[str, Any]:
    """Make `version` (whose directory already exists) the current challenger."""
    read_meta(root, version)
    reg = load(root)
    reg["challenger"] = version
    reg["history"].append({"ts": now_iso(), "action": "register", "version": version})
    save(root, reg)
    return reg


def promotions(reg: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in reg["history"] if r["action"] == "promote"]


def last_gate(reg: dict[str, Any], version: str) -> dict[str, Any] | None:
    found = [r for r in reg["history"] if r["action"] == "gate" and r["version"] == version]
    return found[-1] if found else None


def record_gate(root: Path, version: str, decision: dict[str, Any], today: str) -> dict[str, Any]:
    """Append the gate decision. A pass starts the shadow stage (a restart if already shadowing)."""
    reg = load(root)
    reg["history"].append({"ts": now_iso(), "action": "gate", "version": version, **decision})
    if decision["passed"]:
        reg["shadow"] = {"version": version, "started": today}
    save(root, reg)
    return reg


def promote(root: Path, version: str, note: dict[str, Any] | None = None) -> dict[str, Any]:
    """Move the champion alias to `version`. Policy checks live in `modelcli`."""
    read_meta(root, version)
    reg = load(root)
    reg["history"].append(
        {
            "ts": now_iso(),
            "action": "promote",
            "version": version,
            "previous": reg["champion"],
            **(note or {}),
        }
    )
    reg["champion"] = version
    if reg["challenger"] == version:
        reg["challenger"] = None
    if reg["shadow"] and reg["shadow"]["version"] == version:
        reg["shadow"] = None
    save(root, reg)
    return reg


def rollback_target(reg: dict[str, Any]) -> str | None:
    """Replay the history: each promote pushes the champion it replaced, each rollback pops."""
    stack: list[str | None] = []
    for rec in reg["history"]:
        if rec["action"] == "promote":
            stack.append(rec["previous"])
        elif rec["action"] == "rollback" and stack:
            stack.pop()
    if not stack:
        raise RegistryError("nothing to roll back: no promotion in the history")
    return stack[-1]


def rollback(root: Path) -> dict[str, Any]:
    """Move the champion alias back to the model it replaced (possibly to none)."""
    reg = load(root)
    target = rollback_target(reg)
    reg["history"].append(
        {"ts": now_iso(), "action": "rollback", "version": reg["champion"], "to": target}
    )
    reg["champion"] = target
    save(root, reg)
    return reg


def list_versions(root: Path) -> list[dict[str, Any]]:
    """Every version directory with its role and headline metrics, newest first."""
    reg = load(root)
    out: list[dict[str, Any]] = []
    for meta_path in sorted(root.glob(f"*/{META_FILE}")):
        meta: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
        v = meta_path.parent.name
        role = (
            "champion" if v == reg["champion"] else "challenger" if v == reg["challenger"] else ""
        )
        if reg["shadow"] and reg["shadow"]["version"] == v:
            role = (role + "+shadow").strip("+")
        out.append(
            {
                "version": v,
                "role": role,
                "trained_at": meta.get("trained_at"),
                "mdape": meta.get("mdape"),
                "coverage90": meta.get("coverage90"),
            }
        )
    return sorted(out, key=lambda r: str(r["trained_at"]), reverse=True)
