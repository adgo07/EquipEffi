"""生成或复核打包前的算法来源，wheel 与 EXE 使用同一语义版本及代码指纹。"""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "equipeffi"
DESTINATION = PACKAGE / "resources" / "standards" / "extended_rule_fingerprints.json"
FAMILIES = {
    "air_water": ("GB 19761-2020", "GB 28381-2026", "GB 32030-2022"),
    "climate": ("GB 19576-2019", "GB 37479-2019", "GB 21454-2021", "GB 29541-2013", "GB 19577-2024"),
    "furnace": ("GB/T 36561-2018",),
}


def build_manifest():
    from equipeffi.domain.devices.extended.rule_versions import STANDARD_RULE_VERSIONS

    manifest = {}
    for family, standards in FAMILIES.items():
        for standard in standards:
            paths = ["application/services/extended_analysis.py", "domain/devices/extended/reference_data.py",
                     f"domain/devices/extended/{family}.py"]
            if standard in {"GB 19761-2020", "GB 28381-2026", "GB 32030-2022", "GB 19577-2024",
                            "GB 21454-2021", "GB/T 36561-2018"}:
                paths.append("domain/devices/extended/grading_decisions.py")
            if family == "climate":
                paths.append("domain/evaluation/decimal_math.py")
            if standard == "GB 19761-2020":
                paths.append("domain/devices/extended/fan_parameters.py")
            if standard == "GB 32030-2022":
                for module in ("large_pump_points", "mixed_submersible", "sewage_pump_points",
                               "small_pump_annex", "small_pump_points", "well_submersible"):
                    paths.append(f"domain/devices/extended/{module}.py")
            # Normalize only source line endings so the same code identifies
            # identically in a Windows worktree and in Linux CI.
            sources = {path: sha256((PACKAGE / path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                       for path in paths}
            resource = f"resources/standards/grading_decisions_{family}.json"
            rule_hashes = {}
            for rule in json.loads((PACKAGE / resource).read_bytes()):
                codes = rule["standard"]
                if standard in ([codes] if isinstance(codes, str) else codes):
                    encoded = json.dumps(rule, sort_keys=True, ensure_ascii=False).encode("utf-8")
                    rule_hashes[rule["id"]] = sha256(encoded).hexdigest()
            sources.update({f"{resource}#{key}": value for key, value in rule_hashes.items()})
            digest = sha256(json.dumps(sources, sort_keys=True).encode("ascii")).hexdigest()
            manifest[standard] = {"rule_version": STANDARD_RULE_VERSIONS[standard],
                                  "sha256": digest, "sources": sources}
    return manifest


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    content = json.dumps(build_manifest(), ensure_ascii=False, indent=2) + "\n"
    if sys.argv[1:] == ["--check"]:
        if content != DESTINATION.read_text(encoding="utf-8"):
            raise SystemExit("计算代码与已发布算法指纹不一致")
    elif not sys.argv[1:]:
        DESTINATION.write_bytes(content.encode("utf-8"))
    else:
        raise SystemExit("用法：build_extended_rule_fingerprints.py [--check]")
