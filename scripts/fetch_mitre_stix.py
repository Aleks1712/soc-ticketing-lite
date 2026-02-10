from __future__ import annotations

"""
Fetch MITRE ATT&CK Enterprise STIX JSON locally.

Why:
- `mitreattack-python` works best when you have the official STIX dataset locally.
- We keep the big JSON out of git; you download it when you need it.

Usage:
  source .venv/bin/activate
  pip install -r requirements-mitre.txt
  python -m scripts.fetch_mitre_stix
"""

from pathlib import Path
import json

import requests

from app.core.config import settings


DEFAULT_URL = "https://raw.githubusercontent.com/mitre/cti/master/enterprise-attack/enterprise-attack.json"
REPO_ROOT = Path(__file__).resolve().parents[1]


def _build_index(stix_path: Path, index_path: Path) -> None:
    """
    Build a small mapping: external_id -> {name, tactics}.

    This makes API calls fast because we don't need to parse/query the whole STIX
    bundle at runtime.
    """
    data = json.loads(stix_path.read_text(encoding="utf-8"))
    objects = data.get("objects", [])

    # Map tactic shortname -> tactic display name
    tactic_name_by_short: dict[str, str] = {}
    for o in objects:
        if o.get("type") == "x-mitre-tactic":
            short = o.get("x_mitre_shortname")
            name = o.get("name")
            if short and name:
                tactic_name_by_short[str(short)] = str(name)

    idx: dict[str, dict] = {}
    for o in objects:
        if o.get("type") != "attack-pattern":
            continue
        if o.get("revoked") is True:
            continue

        # external_id lives in external_references
        ext_id: str | None = None
        for ref in o.get("external_references", []) or []:
            if ref.get("source_name") == "mitre-attack" and ref.get("external_id"):
                ext_id = str(ref["external_id"])
                break
        if not ext_id or not ext_id.startswith("T"):
            continue

        # tactics via kill_chain_phases phase_name -> tactic shortname
        tactics: list[str] = []
        for kcp in o.get("kill_chain_phases", []) or []:
            if kcp.get("kill_chain_name") != "mitre-attack":
                continue
            phase = kcp.get("phase_name")
            if not phase:
                continue
            # phase_name is shortname (e.g. "credential-access")
            tactics.append(tactic_name_by_short.get(str(phase), str(phase)))

        idx[ext_id] = {"name": o.get("name") or ext_id, "tactics": sorted(set(tactics))}

    index_path.write_text(json.dumps(idx, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Built index → {index_path} ({len(idx)} techniques)")


def main() -> None:
    out_path = Path(settings.mitre_stix_path)
    if not out_path.is_absolute():
        out_path = REPO_ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"Downloading ATT&CK STIX → {out_path} ...")
    r = requests.get(DEFAULT_URL, timeout=60)
    r.raise_for_status()
    out_path.write_bytes(r.content)
    print(f"Done. ({out_path.stat().st_size} bytes)")

    # Build a fast lookup index for API usage.
    index_path = Path(settings.mitre_index_path)
    if not index_path.is_absolute():
        index_path = REPO_ROOT / index_path
    _build_index(out_path, index_path)


if __name__ == "__main__":
    main()

