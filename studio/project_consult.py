"""Project evidence supplied to owner and production-agent consultation."""
import re
from pathlib import Path

import harness_tools
import production_project
import brain_reference
from core_adapter import CORE


def evidence(project_id, text="", shot_id=None):
    if shot_id is not None and (not isinstance(shot_id, str) or not re.fullmatch(r"[\w-]{1,40}", shot_id)):
        raise ValueError("Invalid shot ID")
    if shot_id is None and isinstance(text, str):
        selected = re.search(r"\bS\d{1,4}\b", text, re.IGNORECASE)
        shot_id = selected[0].upper() if selected else None
    context = harness_tools.context(project_id)
    director = context["director"]
    production = context["production"]
    lines = [f"Project: {context['project']['name'][:100]}",
             f"PROJECT_STATE.json — stage: {production['stage'] or 'not initialized'}."]
    for name, label in (("current_user_direction", "Current user direction"), ("exact_next_action", "Next action")):
        value = director.get(name)
        if isinstance(value, str) and value:
            lines.append(f"OPERATING_ORDER.json — {label}: {value[:560]}")
    if shot_id and production['initialized']:
        status = production_project.status(project_id)
        path = Path(status['project_dir']) / "SCRIPT.json"
        script = production_project._read_json(path, {})
        for shot in script.get("entries", []):
            if isinstance(shot, dict) and str(shot.get("shot_id", "")).lower() == shot_id.lower():
                details = "; ".join(f"{key}: {shot[key]}" for key in (
                    "story_action", "visual_media", "animation_behavior", "start_frame", "end_frame"
                ) if key in shot)
                authority = "locked" if script.get("locked") else "draft"
                lines.append(f"SCRIPT.json — {shot_id} ({authority}): {details[:560]}")
                break
    registry = (CORE.core_repo / "general/reusable/fx_v2/registry.json"
                if CORE.status().get("bootstrapped") else brain_reference.REGISTRY)
    if shot_id and CORE.status().get("bootstrapped"):
        from general.reusable.tools.scene_coverage import inventory
        catalog=inventory(CORE.core_repo)
        lines.append("Use scene.plan to resolve the complete specialist graph, scene.lock after Director review, and scene.schedule for project-wide worker admission, scene.status for full accepted-set reconciliation, and scene.dispatch for approved tasks. Render/film coverage still requires explicit decisions. Available identities: "+", ".join(sorted(catalog)))
    lines.append(brain_reference.references("\n".join([str(text or ""), *lines]), registry=registry))
    return "\n".join(lines)
