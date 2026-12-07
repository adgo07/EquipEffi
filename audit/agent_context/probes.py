"""Run the five preregistered behavioral groups against the candidate on PYTHONPATH."""
from dataclasses import dataclass
from types import SimpleNamespace
import json
from equipeffi.presentation.qt.labels import saved_record_conclusion


@dataclass(frozen=True)
class Entry:
    standard_code: str | None
    ui_conclusion: str = "原始结论"
    evaluation_status: str = "OUT_OF_STANDARD_SCOPE"
    grade: str | None = None


def cases():
    snapshot = {"requires_category_confirmation": True}
    yield "punctuation", 2, [(Entry("GB 19762" + sep + "2025"), None, "不在范围") for sep in ("—", "–", "－", "-")]
    yield "spacing", 2, [(Entry(code), snapshot, "无法评价") for code in
                         ("GB19762-2025", "  GB   19762 - 2025 ", "GB　19762－2025")]
    yield "missing", 1, [(entry, None, "原始结论") for entry in
                         (Entry(None), Entry(""), SimpleNamespace(ui_conclusion="原始结论"))]
    yield "other", 2, [(Entry(code, "  三等 "), snapshot, "  三等 ") for code in
                       ("GB 19761—2020", "GB 19762-2024", "GB/T 19762-2025", "GB 19762-20250")]
    yield "fallback", 1, [(Entry("GB 19762-2025"), None, "不在范围"),
                          (Entry("GB 19762-2025", "", "SUCCESS", "2"), None, "2级"),
                          (Entry("GB 19762-2025"), snapshot, "无法评价")]


if __name__ == "__main__":
    results = {}
    for group, weight, examples in cases():
        failures = []
        for entry, snapshot, expected in examples:
            before = (vars(entry).copy(), snapshot.copy() if snapshot else snapshot)
            try:
                actual = saved_record_conclusion(entry, snapshot)
            except Exception as exc:
                actual = type(exc).__name__
            if actual != expected or before != (vars(entry), snapshot):
                failures.append([str(vars(entry)), expected, actual])
        results[group] = {"points": 0 if failures else weight, "failures": failures}
    print(json.dumps(results, ensure_ascii=False))
