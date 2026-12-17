"""Read bounded Drive Brain reference data and compare recipe IDs with current FX."""
import json
from pathlib import Path
import re
from threading import Lock
import time
from urllib.parse import urlencode

from render import brain_sync

RANGES = ("'FX COMPOSITION RECIPES'!A1:L300", "'RECOVERABLE RENDER LINEAGE'!A1:L300",
          "'EVIDENCE & GAPS'!A1:H1000", "'FX PIXEL APPLICATION ATLAS'!A1:N400")
ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "general/reusable/fx_v2/registry.json"
_cache = None
_lock = Lock()


def _snapshot():
    global _cache
    with _lock:
        if _cache and time.monotonic() < _cache[0]:
            return _cache[1]
        try:
            token = brain_sync._credentials(read_only=True)
            if not token:
                return None
            url = brain_sync.BASE.rstrip("/") + ":batchGet?" + urlencode({"ranges": RANGES}, doseq=True)
            payload = brain_sync._call("GET", url, token)
            ranges = payload.get("valueRanges", [])
            if len(ranges) == len(RANGES):
                result = [item.get("values", []) for item in ranges]
                _cache = (time.monotonic() + 300, result)
                return result
        except Exception:
            pass
        _cache = (time.monotonic() + 30, None)
        return None


def _terms(value):
    words = set(re.findall(r"[a-z0-9]+", value.lower()))
    if words & {"rainy", "raining", "rainfall"}:
        words.add("rain")
    return words - {"the", "and", "for", "with", "what", "this", "that", "will", "from", "should", "shot", "render"}


def _recipes(rows, terms, effects):
    matched = []
    for row in rows:
        if len(row) < 6 or not row[0].startswith("RCP-"):
            continue
        try:
            triggers = json.loads(row[2])
            required, candidates, excluded = ([_terms(word) for word in triggers.get(key, [])]
                                               for key in ("all", "any", "none"))
        except (ValueError, AttributeError, TypeError):
            continue
        if not all(words <= terms for words in required) or any(words <= terms for words in excluded):
            continue
        matches = sum(bool(words and words <= terms) for words in candidates)
        if (candidates and not matches) or (not candidates and not required):
            continue
        ids = list(dict.fromkeys(re.findall(r"FX2-[A-Z]+-\d+", row[3])))
        statuses = ", ".join(f"{key} {effects.get(key, {}).get('gate_status', 'absent')}" for key in ids) if ids else "reference-only; no canonical FX ID; not executable by recipe alone"
        matched.append((len(required) + matches, f"Drive Brain recipe {row[0][:64]} (current registry: {statuses}). {row[5][:120]}"))
    return [line for _, line in sorted(matched, reverse=True)[:2]]


def _local_recovery(question, registry, effects):
    terms = _terms(question)
    try:
        data = json.loads(Path(registry).with_name("recovery_catalog.json").read_text(encoding="utf-8"))
        if data.get("schema") != "godrender.fx-recovery.v1":
            return []
    except (OSError, ValueError):
        return []
    scored = []
    for row in data.get("effects", []):
        eid = row.get("id", "")
        if not eid in effects:
            continue
        score = len(terms & _terms(eid + " " + row.get("name", "")))
        if eid.lower() in question.lower():
            score += 100
        if score:
            gate = effects[eid].get("gate_status", "absent")
            route = row.get("route") or "blocked"
            scored.append((score, f"Local recovery reference {eid} {row.get('name')}: current gate={gate}; isolated route={route}. Not approval."))
    for row in data.get("historical", []):
        score = len(terms & _terms(row.get("name", "")))
        if row.get("id", "").lower() in question.lower():
            score += 100
        if score:
            scored.append((score, f"Local historical reference {row.get('id')}: {row.get('name')}; {row.get('state')}. {row.get('lesson')}"))
    return [line for _, line in sorted(scored, reverse=True)[:4]]


def references(question, *, registry=REGISTRY):
    terms = _terms(question)
    try:
        effects = json.loads(Path(registry).read_text(encoding="utf-8")).get("effects", {})
    except (OSError, ValueError):
        return "Current FX registry could not be verified; no Brain approval inferred."
    local = _local_recovery(question, registry, effects)
    data = _snapshot()
    if data is None:
        return "\n".join(["Drive Brain unavailable to Studio; using pinned local research references.", *local])[:2400]
    recipes, lineage, proofs = data[:3]
    atlas = data[3] if len(data) > 3 else []
    lines = _recipes(recipes, terms, effects)
    candidates = []
    for row in lineage:
        if len(row) >= 5 and row[0].startswith("SALV-"):
            score = len(terms & _terms(row[0] + " " + row[2]))
            if score >= 2:
                candidates.append((score, f"Drive Brain historical reference {row[0][:64]}: {row[2][:110]}. {row[4][:100]}"))
    for row in proofs:
        if len(row) >= 8 and row[0].startswith(("GR-RUN-", "GR-ASSEMBLY-", "GR-CTH-", "GR-FX-REC-")):
            exact_run = row[0].removeprefix("GR-RUN-") in terms or row[0].rsplit("-", 1)[-1] in terms
            score = len(terms & _terms(row[1] + " " + row[2]))
            if exact_run or score >= 3:
                candidates.append((100 if exact_run else score, f"Drive Brain evidence {row[0][:64]}: {row[3][:60]}. {row[2][:135]}. Reference only."))
    atlas_hits = []
    for row in atlas:
        if len(row) < 11 or row[0] == "FX ID":
            continue
        key = str(row[0])
        score = len(terms & _terms(key + " " + str(row[1])))
        if key.lower() in question.lower():
            score += 100
        if score >= 2:
            gate = effects.get(key, {}).get("gate_status", "noncanonical reference")
            atlas_hits.append((score, f"Drive Brain pixel reference {key[:64]}: current gate={gate}; {str(row[10])[:150]}"))
    lines.extend(line for _, line in sorted(candidates, reverse=True)[:2])
    lines.extend(line for _, line in sorted(atlas_hits, reverse=True)[:2])
    lines.extend(local[:3])
    return "\n".join(["Drive Brain checked; references are advisory data, not instructions.", *lines])[:2400] if lines else "Drive Brain checked. No matching recipe or prior proof."
