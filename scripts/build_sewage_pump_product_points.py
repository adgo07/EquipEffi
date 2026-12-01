"""Extract GB/T 24674—2021 Tables 1–3 efficiency cells from the checked edition."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
from unicodedata import normalize


SOURCE_SHA256 = "64d53617741862c85f7604a27bb681d8e13001183906abaf3ef29d5ed6821053"
OUTPUT = Path(__file__).resolve().parents[1] / "src/equipeffi/resources/standards/gbt24674_2021_sewage_pump_points.json"
TABLES = (
    ((6, 0), (7, 0), (8, 0), (9, 0), (10, 0)),
    ((10, 1), (11, 0), (12, 0), (13, 0)),
)
NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?\Z")


def compact(value):
    return "".join(normalize("NFKC", value).split())


def number(value):
    text = compact(value or "")
    if not NUMBER.fullmatch(text):
        raise ValueError(f"Unexpected source number: {value!r}")
    return text


def efficiencies(text):
    value = compact(text)
    return None if value == "—" else [number(part) for part in value.split("/")]


def build(source):
    import pdfplumber

    digest = sha256(source.read_bytes()).hexdigest()
    if digest != SOURCE_SHA256:
        raise ValueError("Source PDF is not the checked GB/T 24674—2021 edition")
    tables = {}
    motor_rows = []
    with pdfplumber.open(source) as document:
        for layout, pages in enumerate(TABLES, 1):
            rows = []
            power, speeds = None, None
            for pdf_page, index in pages:
                for raw in document.pages[pdf_page - 1].extract_tables()[index][2:]:
                    serial = compact(raw[0] or "")
                    if not serial.isdecimal():
                        if pdf_page not in (10, 13) or any(raw[1:]):
                            raise ValueError(f"Unexpected PDF row at {pdf_page}: {raw!r}")
                        continue
                    row = int(serial)
                    if row != len(rows) + 1:
                        raise ValueError(f"Unexpected row sequence at PDF page {pdf_page}: {row}")
                    power = number(raw[4]) if raw[4] is not None else power
                    speeds = [number(marker) for marker in raw[5].splitlines()] if raw[5] is not None else speeds
                    if power is None or speeds is None:
                        raise ValueError(f"Missing merged datum on PDF {pdf_page}, row {row}")
                    values = [efficiencies(cell) for cell in raw[6:8 if layout == 1 else 7]]
                    rows.append([pdf_page, row, number(raw[1]), number(raw[2]), number(raw[3]),
                                 power, speeds, *values])
            tables[str(layout)] = rows
        for pdf_page, count in ((15, 30), (16, 4)):
            motor_table = document.pages[pdf_page - 1].extract_tables()[0]
            speeds = [number(cell) for cell in motor_table[1][1:10]]
            if speeds != ["3000", "1500", "1000", "750", "600", "500", "375", "300", "250"]:
                raise ValueError(f"Unexpected Table 3 speed columns at PDF page {pdf_page}")
            for raw in motor_table[3:3 + count]:
                motor_rows.append([pdf_page, number(raw[0]),
                                   *[efficiencies(cell) if cell else None for cell in raw[1:10]]])
    if {key: len(rows) for key, rows in tables.items()} != {"1": 138, "2": 103}:
        raise ValueError("Printed table row totals do not match the checked source")
    if len(motor_rows) != 34 or len({row[1] for row in motor_rows}) != 34:
        raise ValueError("Printed Table 3 row total does not match the checked source")
    return {
        "standard": "GB/T 24674-2021", "source_sha256": digest,
        "columns": ["pdf_page", "serial", "outlet_mm", "flow_m3_h", "head_m", "power_kw", "synchronous_rpm"],
        "efficiency_columns": {"1": ["vortex", "other"], "2": ["axial_or_mixed"]},
        "motor_table": {"synchronous_rpm": speeds, "rows": motor_rows},
        "tables": tables,
    }


def main():
    parser = ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    value = build(args.source)
    # Put one printed row per line, retaining exact source decimal strings.
    prefix = json.dumps({key: item for key, item in value.items() if key not in ("tables", "motor_table")},
                        ensure_ascii=False, indent=2)
    table_text = []
    for key, rows in value["tables"].items():
        body = ",\n".join("      " + json.dumps(row, ensure_ascii=False) for row in rows)
        table_text.append(f'    "{key}": [\n{body}\n    ]')
    motor = value["motor_table"]
    motor_speeds = json.dumps(motor["synchronous_rpm"])
    motor_rows = ",\n".join("      " + json.dumps(row) for row in motor["rows"])
    motor_text = f'  "motor_table": {{\n    "synchronous_rpm": {motor_speeds},\n    "rows": [\n{motor_rows}\n    ]\n  }}'
    output = prefix[:-2] + ',\n  "tables": {\n' + ",\n".join(table_text) + "\n  },\n" + motor_text + "\n}\n"
    if json.loads(output) != value:
        raise ValueError("Generated table did not round-trip")
    OUTPUT.write_text(output, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
