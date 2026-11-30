"""Versioned software decisions for disputed standard clauses."""
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json

from .reference_data import _fingerprints


_FAMILY = {
    **dict.fromkeys(("D01", "D02", "D04", "D05", "D07", "D08"), "air_water"),
    **dict.fromkeys(("D03", "D06", "D09"), "climate"),
    **dict.fromkeys((f"D{n}" for n in range(10, 20)), "furnace"),
}
_REQUIRED = {"id", "standard", "table", "metric", "direction", "priority", "boundary",
             "missing", "precision", "support_status", "source"}


@lru_cache(maxsize=None)
def _family_rules(family):
    filename = f"grading_decisions_{family}.json"
    resource = files("equipeffi").joinpath("resources", "standards", filename)
    return json.loads(resource.read_bytes())


@lru_cache(maxsize=None)
def _verified_decision(identifier):
    rules = _family_rules(_FAMILY[identifier])
    selected = [rule for rule in rules if rule.get("id") == identifier]
    if len(selected) != 1 or not all(selected[0].get(key) for key in _REQUIRED):
        raise ValueError(f"{identifier} 判级规则缺失、重复或不完整")
    rule = selected[0]
    content = json.dumps(rule, ensure_ascii=False, sort_keys=True).encode("utf-8")
    digest = sha256(content).hexdigest()
    location = f"resources/standards/grading_decisions_{_FAMILY[identifier]}.json#{identifier}"
    standards = rule["standard"]
    for standard in ([standards] if isinstance(standards, str) else standards):
        if _fingerprints()[standard]["sources"].get(location) != digest:
            raise ValueError(f"{identifier} 判级规则完整性检查失败")
    return dict(rule, source_url=f"docs/governance/GRADING_DECISIONS_20261128.md#{identifier}",
                sha256=digest)


def decision(identifier):
    """Keep mutable result snapshots separate from the checked calculation rules."""
    return deepcopy(_verified_decision(identifier))


def verify_standard_decisions(standard):
    for name in _fingerprints()[standard]["sources"]:
        if name.startswith("resources/standards/grading_decisions_"):
            _verified_decision(name.split("#")[1])


def ordered_limits(values, *, increasing):
    """Lower-is-better grade thresholds ascend; higher-is-better thresholds descend."""
    limits = tuple(Decimal(str(value)) for value in values)
    if not limits or not all(value.is_finite() for value in limits):
        raise ValueError("等级限值缺失或不是有限数")
    if not all(a <= b if increasing else a >= b for a, b in zip(limits, limits[1:])):
        raise ValueError("标准等级限值排序倒挂，请核对适用表和比较方向")
    return limits
