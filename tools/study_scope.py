"""Read the active episode subset without changing the pre-registered manifest."""
import json


def active_plan(folder, manifest):
    original = manifest["plan"]
    path = folder.parent/"presentation-scope.json"
    if not path.exists():
        return original
    scope = json.loads(path.read_text())
    target = scope["task_pairs"][manifest["task"]]
    selected = [r for r in original if r["seed"] == target["seed"]]
    if (selected != original[:2] or len(selected) != 2
            or [r["condition"] for r in selected] != target["order"]
            or set(target["order"]) != {"A","C"} or scope["episode_limit"] != 2*len(scope["task_pairs"])):
        raise ValueError(f"Presentation pair does not match the registered first scene in {folder}")
    return selected
