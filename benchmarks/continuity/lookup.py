"""Controlled comparison of three ways to answer the same missing-evidence request."""

import json

STRATEGIES = ("history", "targeted", "targeted-status")
ASK = (
    'If a value is missing, return only {"missing":"Nxx"} with the affected ID '
    'to request evidence before acting. For a wider gap return only {"fallback":true}. '
    "Never guess. You may ask for history if an original is insufficient.\n"
)


def supplement(ctrl, strategy, read, answer):
    """Look up one open ID at most. Return None when a full reconciliation is needed."""
    mid = answer.get("missing")
    if not isinstance(mid, str):
        return None
    read["requested"] = mid
    if (
        strategy not in ("targeted", "targeted-status")
        or mid not in read["inbox_ids"]
        or answer.get("fallback")
    ):
        return None
    original = ctrl("original", id=mid)
    if not original or original.get("id") != mid or not original.get("text", "").strip():
        return None
    read["original"] = mid
    read["records"] += 1
    return {"original": original}


def resolve(arm, i, read, answer, instruction, parse):
    if "missing" not in answer and not answer.get("fallback"):
        return answer
    extra = supplement(arm.ctrl, arm.strategy, read, answer)
    if extra:
        if arm.strategy == "targeted-status":
            extra["status"] = (arm.fold / "STATUS.md").read_text()
            read["closed_ids_supplied"] = True
        reply = arm.call(
            "lead",
            f"original-{i}",
            instruction
            + 'If still unresolved return only {"fallback":true}.\n'
            + json.dumps(extra),
        )
        answer = parse(reply)
        if "missing" not in answer and not answer.get("fallback"):
            return answer
    # The caller handles one final history lookup, never a loop.
    return {"fallback": True}
