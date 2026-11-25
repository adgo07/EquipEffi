"""Derive climate candidate lookup data from the reviewed standard mappings."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "docs/governance/standard_archive_20261024"
OUTPUT = ROOT / "src/equipeffi/resources/standards/climate_candidate.json"


def mapping_rows(key, pattern):
    path = ROOT / "docs/standards" / key / "STANDARD_MAPPING.md"
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(pattern, line):
            yield [part.strip() for part in line.split("|")[1:-1]]


def records(key):
    return json.loads((ARCHIVE / key / "data/table_values.json").read_text(encoding="utf-8"))


def limits(condition):
    """Translate source intervals to (exclusive lower, inclusive upper)."""
    condition = condition.replace("CC", "").replace("HC", "")
    if match := re.fullmatch(r"(?:([0-9]+)<)?≤([0-9]+)", condition):
        return list(match.groups())
    if match := re.fullmatch(r">([0-9]+)", condition):
        return [match[1], None]
    if condition in {"—", "不按容量分档", "见产品标准名义工况"}:
        return [None, None]
    raise ValueError(f"未知容量区间 {condition}")


def row(table, index, capacity, metrics, *, bounds=(None, None), minimum=None, **extra):
    return dict(table=table, row=index, capacity=capacity, limits=list(bounds), minimum=minimum,
                metrics=metrics, **extra)


def unitary():
    options = (
        "普通风冷单冷", "普通风冷单冷", "普通风冷热泵", "普通风冷热泵",
        "普通水冷", "普通水冷", "机房风冷", "机房水冷", "机房乙二醇经济冷却",
        "机房风冷双冷源", "机房水冷双冷源", "通讯基站", "恒温恒湿",
    )
    for index, _description, metric_unit, grades, *_ in mapping_rows("gb19576_2019", r"^\|[0-9]+\|"):
        i = int(index)
        bounds = {
            1: (None, "14000"), 2: ("14000", None), 3: (None, "14000"),
            4: ("14000", None), 5: ("14000", None), 6: (None, "14000"),
        }.get(i, (None, None))
        capacity = "cooling_capacity_w" if i <= 6 else None
        yield options[i - 1], row("表1", i, capacity,
                                 {metric_unit.split()[0]: grades.split(" / ")},
                                 bounds=bounds, minimum="7000" if capacity else None)


def duct():
    for source_id, cooling, mode, metric, _unit, condition, *rest in mapping_rows(
        "gb37479_2019", r"^\|表[12]-R[0-9]+\|",
    ):
        table, index = source_id.split("-R")
        prefix = "风管送风机组" if table == "表1" else "全新风机组"
        category = f"{prefix} / {cooling}"
        if mode != "源表未细分冷热型":
            category += f" / {mode}"
        yield category, row(table, int(index), "cooling_capacity_w", {metric: rest[:3]},
                            bounds=limits(condition))


def multi_split():
    for table in records("gb21454_2021")["tables"][:4]:
        for i, values in enumerate(table["rows"], start=1):
            name = table["name"]
            if name in {"表1", "表2"}:
                branch, metric = ("风冷单冷", "SEER") if name == "表1" else ("风冷热泵", "APF")
                condition, *grades = values
                metrics = {metric: grades[1::2]}
                if i == 1:
                    metrics["EERmin"] = grades[0::2]
                capacity = "cooling_capacity_w"
            elif name == "表3":
                metric, branch, condition, *grades = values
                branch = f"水冷 / {branch}"
                metrics = {metric: grades}
                capacity = None if condition == "—" else "cooling_capacity_w"
            else:
                condition, g1, g2, g3, cop12, cop20, _pattern = values
                branch = "低环境温度空气源"
                metrics = {"HSPF": [g1, g2, g3], "-12℃ COP": [cop12] * 3, "-20℃ COP": [cop20] * 3}
                capacity = "heating_capacity_w"
            yield branch, row(name, i, capacity,
                              {metric: [format(value, ".2f") for value in grades]
                               for metric, grades in metrics.items()},
                              bounds=limits(condition))


def water_heater():
    for source_id, _capacity, _type, _method, _pump, *rest in mapping_rows(
        "gb29541_2013", r"^\|T1-R[0-9]+\|(?:[^|]+\|){11}$",
    ):
        index = int(source_id.split("-R")[1])
        yield str(index), row("表1", index, None, {"COP": rest[:5]})


def chiller():
    for table, rows in records("gb19577_2024")["tables"].items():
        if table not in {"1", "2", "3", "4", "5", "6", "7", "8"}:
            continue
        for value in rows:
            i = value["source_row"]
            condition = value["capacity"]
            if condition in {"—", "不按容量分档", "见产品标准名义工况"}:
                capacity = None
            elif table == "3" or (table == "4" and "/单热型/" in value["branch"]):
                capacity = "heating_capacity_kw"
            else:
                capacity = "cooling_capacity_kw"

            branch = value["branch"]
            if table == "2":
                branch += "（表2满负荷通道）"
            elif table == "1" and branch in {"舒适型/水冷式", "舒适型/风冷式"}:
                branch += "（表1季节或部分负荷通道）"
            elif table == "3":
                branch = f"低环境温度空气源 / {branch}"
            elif table == "6" and i < 11:
                branch = f"水源高温热泵 / {branch}"
            elif table == "7" and i >= 5:
                branch = f"间接蒸发冷却复合式 / {branch}"
            elif table == "8":
                branch = f"一体式冷水（热泵）机组 / {branch}"
            branches = [branch]
            for compound in ("地埋管式、地表水式", "蒸发冷却式、冷却塔式"):
                if compound in branch:
                    branches = [branch.replace(compound, single) for single in compound.split("、")]

            metric = value["metric"]
            metrics = {metric: value["values"]}
            if table == "2":
                grade3_metric = "IPLV" if "水冷式" in branch else "CSPF"
                metrics = {"COPc": [*value["values"][:2], value["aux_value"]],
                           grade3_metric: [None, None, value["values"][2]]}
            else:
                for suffix in ("", "2"):
                    if value[f"aux{suffix}"]:
                        metrics[value[f"aux{suffix}"]] = [None, None, value[f"aux{suffix}_value"]]
            for category in branches:
                yield category, row(f"表{table}", i, capacity, metrics, bounds=limits(condition))


def build():
    output = {}
    for profile, entries in (
        ("unitary_ac", unitary()), ("duct_ac", duct()), ("multi_split_ac", multi_split()),
        ("heat_pump_water_heater", water_heater()), ("heat_pump_chiller", chiller()),
    ):
        output[profile] = {}
        for category, record in entries:
            output[profile].setdefault(category, []).append(record)
    return output


if __name__ == "__main__":
    OUTPUT.write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
