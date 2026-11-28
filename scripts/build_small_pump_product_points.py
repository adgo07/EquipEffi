"""Derive machine-readable Tables 1–6 from an exact GB/T 25409—2025 source PDF."""

from argparse import ArgumentParser
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re


SOURCE_SHA256 = "0ecf6dce7d65c18f94a5b1acb1d51381e3cd29fd160f87fd4030e62daf3c598f"
OUTPUT = Path(__file__).resolve().parents[1] / "src/equipeffi/resources/standards/gbt25409_2025_small_pump_points.json"
SECTIONS = (
    (9, 0, 1), (10, 0, 1), (11, 0, 1), (12, 0, 1),
    (12, 1, 2), (13, 0, 3),
    (14, 0, 4), (15, 0, 4), (16, 0, 4), (17, 0, 4), (18, 0, 4),
)
POWER_BANDS = {
    # Pdfplumber breaks some horizontal lines on these two tables.
    # The printed merged power cells are bounded by these last sequence numbers.
    2: ((1, "1.1"), (2, "1.5"), (3, "1.8"), (5, "2.2"), (7, "3.0"), (9, "4.0"),
        (12, "5.5"), (14, "7.5"), (15, "11"), (18, "15"), (20, "18.5"), (23, "22")),
    3: ((1, "1.5"), (3, "2.2"), (5, "3.0"), (8, "4.0"), (13, "5.5"), (17, "7.5"),
        (22, "11"), (26, "15"), (29, "18.5"), (33, "22")),
}
EXPECTED_LAST = {1: 77, 2: 23, 3: 33, 4: 130}
MODELS = {
    1: ("QDX", "QX", "Q", "QY", "QS"),
    2: ("QXN", "QX", "Q", "QY", "QS"),
    3: ("QXN", "Q", "QY", "QS"),
    4: ("QD", "QXN", "Q", "QY", "QS"),
}
NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?\Z")
SERIAL = re.compile(r"([0-9]+)(\*)?\Z")


def numeric_text(value):
    if not isinstance(value, str) or NUMBER.fullmatch(value) is None or Decimal(value) <= 0:
        raise ValueError(f"Invalid source number: {value!r}")
    return value


def record(number, page, flow, head, stages, power, poles, efficiencies, table_number):
    return {
        "number": number, "pdf_page": page,
        "flow_m3_h": numeric_text(flow), "head_m": numeric_text(head),
        "stages": stages, "power_kw": numeric_text(power), "motor_poles": poles,
        "efficiency_percent": {
            model: None if value == "—" else numeric_text(value)
            for model, value in zip(MODELS[table_number], efficiencies, strict=True)
        },
    }


def extract_ruled_rows(table, page_number, table_number):
    previous_power = previous_flow = None
    offset = 5 if table_number == 4 else 4
    extracted = table.extract()
    if tuple(extracted[1][offset:]) != MODELS[table_number]:
        raise ValueError(f"Unexpected columns for Table {table_number} on PDF page {page_number}")
    for cells in extracted[2:]:
        serial = SERIAL.fullmatch((cells[0] or "").strip().replace("\n", "").strip("*"))
        if serial is None:
            if cells[0] and cells[0].startswith("注"):
                continue
            raise ValueError(f"Unexpected row: {cells!r}")
        number = int(serial[1])
        if cells[1] is not None:
            previous_flow = cells[1]
        if cells[offset - 1] is not None:
            previous_power = cells[offset - 1]
        stages = int(cells[3]) if table_number == 4 else 1
        yield record(number, page_number, previous_flow, cells[2], stages, previous_power,
                     4 if "*" in cells[0] else 2,
                     cells[offset:], table_number)


def extract_words_by_row(page, table, page_number, table_number):
    # Table 2 and 3 have a broken grid in the PDF text geometry. Use numeric
    # sequence y anchors, printed x rulings and independently transcribed power bands.
    rulings = sorted({cell[n] for cell in table.cells for n in (0, 2)})
    words = page.crop(table.bbox).extract_words()

    def column(left_index):
        left, right = rulings[left_index:left_index + 2]
        return [word for word in words if left < (word["x0"] + word["x1"]) / 2 < right]

    series = column(0)
    powers = POWER_BANDS[table_number]
    printed_powers = [word["text"] for word in column(3) if NUMBER.fullmatch(word["text"])]
    if printed_powers != [power for _, power in powers]:
        raise ValueError(f"Power column drift on PDF page {page_number}: {printed_powers!r}")

    def word_at(samples, row_top):
        values = [sample["text"] for sample in samples if abs(sample["top"] - row_top) < 2]
        value, = values
        return value

    flow, head = column(1), column(2)
    types = tuple(column(index) for index in range(4, len(rulings) - 1))
    for anchor in series:
        if not anchor["text"].isdigit():
            continue
        number = int(anchor["text"])
        top = anchor["top"]
        starred = any(word["text"] == "*" and abs(word["top"] - top) < 5 for word in series)
        power = next(power for end, power in powers if number <= end)
        yield record(
            number, page_number, word_at(flow, top), word_at(head, top), 1, power,
            4 if starred else 2, [word_at(values, top) for values in types], table_number,
        )


def extract_motor_guarantees(pdf):
    specifications = (
        (5, 19, ("充油式", "充水式", "干式"), {1: "oil_2", 4: "water_2", 7: "dry_2", 10: "dry_4"}, 16),
        (6, 20, ("干式",), {1: "dry_2", 4: "dry_4"}, 10),
    )
    tables = {}
    for number, page, types, columns, count in specifications:
        cells = pdf.pages[page - 1].extract_tables()[0]
        observed_types = tuple(value for value in cells[0][1:] if value)
        if observed_types != types or any("效率" not in cells[2][index] for index in columns):
            raise ValueError(f"Unexpected motor efficiency header on PDF page {page}")
        rows = {}
        for source in cells[3:]:
            if source[0].startswith("注"):
                continue
            value = numeric_text(source[0])
            if value in rows:
                raise ValueError(f"Duplicate motor power {value!r} on PDF page {page}")
            rows[value] = {branch: None if source[index] == "—" else numeric_text(source[index])
                           for index, branch in columns.items()}
        if len(rows) != count:
            raise ValueError(f"Unexpected motor guarantee row count on PDF page {page}")
        tables[number] = {"pdf_page": page, "power_kw": rows}
    return tables


def build(source):
    import pdfplumber

    if sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("The PDF does not match the reviewed GB/T 25409—2025 source.")
    tables = {number: [] for number in EXPECTED_LAST}
    with pdfplumber.open(source) as pdf:
        for page_number, position, number in SECTIONS:
            page = pdf.pages[page_number - 1]
            table = page.find_tables()[position]
            if number in POWER_BANDS:
                rows = extract_words_by_row(page, table, page_number, number)
            else:
                rows = extract_ruled_rows(table, page_number, number)
            tables[number].extend(rows)
        motor_tables = extract_motor_guarantees(pdf)
    for number, rows in tables.items():
        if [row["number"] for row in rows] != list(range(1, EXPECTED_LAST[number] + 1)):
            raise ValueError(f"Missing, reordered or duplicate sequence number in Table {number}.")
    return {"standard": "GB/T 25409-2025", "source_sha256": SOURCE_SHA256,
            "tables": tables, "motor_tables": motor_tables}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--check", action="store_true", help="Check the checked-in data without writing it")
    args = parser.parse_args()
    content = (json.dumps(build(args.source), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.check:
        if OUTPUT.read_bytes() != content:
            raise SystemExit("Table data differs from the verified source derivation.")
    else:
        OUTPUT.write_bytes(content)


if __name__ == "__main__":
    main()
