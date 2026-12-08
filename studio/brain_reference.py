"""Read bounded Drive Brain reference data and compare recipe IDs with current FX."""
import json
from pathlib import Path
import re
from threading import Lock
import time
from urllib.parse import urlencode

from render import brain_sync

RANGES = ("'FX COMPOSITION RECIPES'!A1:G250", "'RECOVERABLE RENDER LINEAGE'!A1:F250",
          "'EVIDENCE & GAPS'!A1:H1000")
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
        if not ids:
            continue
        statuses = ", ".join(f"{key} {effects.get(key, {}).get('gate_status', 'absent')}" for key in ids)
        matched.append((len(required) + matches, f"Drive Brain recipe {row[0][:64]} (current registry: {statuses}). {row[5][:120]}"))
    return [line for _, line in sorted(matched, reverse=True)[:2]]


def references(question, *, registry=REGISTRY):
    data = _snapshot()
    if data is None:
        return "Drive Brain unavailable to Studio."
    terms = _terms(question)
    try:
        effects = json.loads(registry.read_text(encoding="utf-8")).get("effects", {})
    except (OSError, ValueError):
        return "Drive Brain checked. Current FX registry could not be verified."
    recipes, lineage, proofs = data
    lines = _recipes(recipes, terms, effects)
    candidates = []
    for row in lineage:
        if len(row) >= 5 and row[0].startswith("SALV-"):
            score = len(terms & _terms(row[2]))
            if score >= 2:
                candidates.append((score, f"Drive Brain historical reference {row[0][:64]}: {row[2][:110]}. {row[4][:100]}"))
    for row in proofs:
        if len(row) >= 8 and row[0].startswith(("GR-RUN-", "GR-ASSEMBLY-")) and row[7] == "PROOF_STORED_NOT_CREATIVE_APPROVAL":
            exact_run = row[0].removeprefix("GR-RUN-") in terms or row[0].rsplit("-", 1)[-1] in terms
            score = len(terms & _terms(row[1] + " " + row[2]))
            if exact_run or score >= 3:
                candidates.append((100 if exact_run else score, f"Drive Brain technical proof {row[0][:64]}: {row[2][:135]}"))
    lines.extend(line for _, line in sorted(candidates, reverse=True)[:2])
    return "\n".join(lines)[:1200] if lines else "Drive Brain checked. No matching recipe or prior proof."
