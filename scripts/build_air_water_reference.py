
"""Derive offline candidate tables from the standard archive transcriptions."""

from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "specs/equipment_efficiency/source_standards"
TARGET = ROOT / "src/equipeffi/resources/standards/air_water_candidate.json"


def read_source(relative_path, hashes):
    data = (SOURCE / relative_path).read_bytes().replace(b"\r\n", b"\n")
    hashes[relative_path] = sha256(data).hexdigest()
    return json.loads(data.decode("utf-8"), parse_float=str)


def interval(text, symbol):
    """Normalize the source inequalities while retaining open/closed endpoints."""
    if text == "不适用":
        return [None, False, None, False]
    number = r"[0-9]+(?:\.[0-9]+)?"
    symbol = re.escape(symbol)
    match = re.fullmatch(rf"(?:({number})([<≤]))?{symbol}(?:([<≤>≥])({number}))?", text)
    if match is None:
        raise ValueError(text)
    lower, lower_comparison, upper_comparison, upper = match.groups()
    if upper_comparison in (">", "≥"):
        assert lower is None
        return [upper, upper_comparison == "≥", None, False]
    return [lower, lower_comparison == "≤", upper, upper_comparison == "≤"]


def derive():
    hashes = {}
    fan_rows = read_source("gb19761_2020/data/table_values.json", hashes)
    fans = {str(number): [] for number in (1, 2, 3, 4)}
    for row in fan_rows:
        number = row["table"]
        fans[str(number)].append([
            interval(row["condition"], "γ" if number == 3 else "ψ"),
            interval(row["ns"], "ns"),
            interval(row["size"], "No"),
            [None if row[f"g{grade}"] is None else str(row[f"g{grade}"]) for grade in (1, 2, 3)],
            f"表{number}!E{row['xlsx_row']}:G{row['xlsx_row']}（原文PDF第{row['pdf_page']}页）",
        ])
    assert [len(rows) for rows in fans.values()] == [24, 49, 12, 50]

    blowers = {}
    for table in read_source("gb28381_2026/table_values.json", hashes)["tables"]:
        points = {}
        for row in table["rows"]:
            tokens = [None if token == "—" else token for token in row["tokens"]]
            point = points.setdefault(row["flow"], {"thresholds": [], "rows": []})
            if row["grade"] is None:
                assert not point["thresholds"]
                point["thresholds"].extend([[token] for token in tokens])
            else:
                assert row["grade"] == len(point["thresholds"]) + 1
                point["thresholds"].append(tokens)
            point["rows"].append(row["xlsx_row"])
        blowers[str(table["id"])] = {"pressures": table["pressures"], "points": points}
    assert [len(table["points"]) for table in blowers.values()] == [34, 24, 30, 32, 32, 21]

    pumps = {}
    for table in read_source("gb32030_2022/data/tables.json", hashes):
        rows = []
        for row in table["rows"]:
            grade, lower, lower_op, upper, upper_op, *deltas = row
            assert lower_op == (">" if lower is not None else "")
            assert upper_op == ("≤" if upper is not None else "")
            rows.append([
                grade,
                [None if lower is None else str(lower), False, None if upper is None else str(upper), True],
                [None if delta is None else str(delta) for delta in deltas],
            ])
        pumps[str(table["n"])] = {"branches": table["branches"], "rows": rows}
    assert [len(table["rows"]) for table in pumps.values()] == [9, 12, 18, 15, 6, 15]
    return {"source_sha256": hashes, "fan": fans, "blower": blowers, "submersible": pumps}


if __name__ == "__main__":
    TARGET.write_bytes((json.dumps(derive(), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
