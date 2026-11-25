"""Transcribe GB/T 2816—2014 Table 1 from the pinned local PDF."""
from argparse import ArgumentParser
from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re

import pdfplumber
from pypdf import PdfReader


SOURCE_SHA256 = "a206c64d83564b1364abd114c1d72c1c6d6f871f62c743fd2676c36b0e9899a9"
TARGET = Path(__file__).resolve().parents[1] / "src/equipeffi/resources/standards/gbt2816_2014_well_pump_points.json"
MODEL = re.compile(r"(\d+)QJ(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
# Physical vector-column boundaries of the pinned source. They apply to all continuations.
COLUMN_EDGES = (9.845, 100.09, 163.26, 226.43, 289.6, 352.77, 415.94, 470.96)


def locate_words(page, top, bottom):
    for word in page.extract_words():
        x = (word["x0"] + word["x1"]) / 2
        # The embedded font's extracted box is shifted down by one font height.
        y = word["top"] - word["height"] / 2
        if COLUMN_EDGES[0] < x < COLUMN_EDGES[-1] and top - 0.1 <= y <= bottom + 0.1:
            yield bisect_right(COLUMN_EDGES, x) - 1, x, y, word["text"]


def vector_boundaries(page, column, top, bottom):
    middle = (COLUMN_EDGES[column] + COLUMN_EDGES[column + 1]) / 2
    lines = sorted({
        round(line["top"], 1) for line in page.lines
        if line["width"] > 1 and line["height"] < 0.1 and line["x0"] < middle < line["x1"]
        and top - 0.15 <= line["top"] <= bottom + 0.15
    })
    if len(lines) < 2 or lines[0] != top or lines[-1] != bottom:
        raise ValueError(f"Unrecognized boundary for PDF {page.page_number} column {column}")
    return lines


def cell_value(words, low, high, pdf_page, row, column):
    selected = sorted(
        (y, x, text) for x, y, text in words if low <= y < high
    )
    if not selected or selected[-1][0] - selected[0][0] > 2:
        raise ValueError(f"Unresolved PDF {pdf_page} row {row} column {column}")
    number = "".join(text for _, _, text in sorted(selected, key=lambda word: word[1]))
    if not NUMBER.fullmatch(number):
        raise ValueError(f"Non-numeric PDF {pdf_page} row {row} column {column}: {number}")
    return number


def read_page(page, pdf_text):
    pdf_page = page.page_number
    top = {5: 343.1, 31: 222.7}.get(pdf_page, 206.8)
    bottom = 516.0 if pdf_page == 31 else 816.1
    words = defaultdict(list)
    for column, x, y, text in locate_words(page, top, bottom):
        words[column].append((x, y, text))
    model_cells = [(y, value) for _, y, value in words[0] if MODEL.fullmatch(value)]
    raw_models = MODEL.findall(pdf_text)
    if pdf_page == 5:
        raw_models = raw_models[1:]  # The model example precedes Table 1.
    if [MODEL.fullmatch(model).groups() for _, model in model_cells] != raw_models:
        raise ValueError(f"PDF {pdf_page} model sequence differs across parsers")

    boundaries = {column: vector_boundaries(page, column, top, bottom) for column in range(1, 7)}
    unique_cells = {}
    rows = []
    for row, (center, model) in enumerate(model_cells, 1):
        values = []
        for column, lines in boundaries.items():
            index = bisect_right(lines, center)
            low, high = lines[index - 1:index + 1]
            position = column, low, high
            if position not in unique_cells:
                unique_cells[position] = cell_value(words[column], low, high, pdf_page, row, column)
            values.append(unique_cells[position])
        rows.append([row, model, *values])

    # Independent PDF text reader validates every vector-selected originating cell,
    # including repeated values printed in separate merged regions.
    text = pdf_text.rsplit(model_cells[-1][1], 1)[1]
    if pdf_page == 31:
        text = text.split("4.3.2", 1)[0]
    text_numbers = [line.strip() for line in text.splitlines() if NUMBER.fullmatch(line.strip())]
    cell_numbers = [value for _, value in sorted(unique_cells.items())]
    if text_numbers[:len(cell_numbers)] != cell_numbers:
        raise ValueError(f"PDF {pdf_page} normative numeric cells differ across parsers")
    return {"pdf_page": pdf_page, "rows": rows}


def read_source(source):
    if sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Unexpected source SHA-256 for GB/T 2816—2014")
    reader = PdfReader(source)
    with pdfplumber.open(source) as document:
        pages = [read_page(document.pages[index], reader.pages[index].extract_text()) for index in range(4, 31)]
    mismatches = []
    for page in pages:
        for row, model, flow, head, *_ in page["rows"]:
            _, model_flow, model_head = MODEL.fullmatch(model).groups()
            if Decimal(model_flow) != Decimal(flow) or Decimal(model_head) != Decimal(head):
                mismatches.append((page["pdf_page"], row))
    if sum(len(page["rows"]) for page in pages) != 1130 or mismatches != [(6, 1), (6, 2), (6, 3)]:
        raise ValueError("Unexpected Table 1 shape or source conflicts")
    return pages


def encode(pages):
    header = {
        "standard": "GB/T 2816-2014",
        "source_sha256": SOURCE_SHA256,
        "columns": ("row", "model", "flow_m3_h", "head_m", "rated_speed_rpm",
                    "pump_efficiency_pct", "paired_motor_power_kw", "radial_size_mm"),
    }
    prefix = json.dumps(header, ensure_ascii=False, indent=2).removesuffix("\n}")
    body = ",\n".join(
        '    {\n      "pdf_page": ' + str(page["pdf_page"]) + ',\n      "rows": [\n'
        + ",\n".join("        " + json.dumps(row, ensure_ascii=False) for row in page["rows"])
        + "\n      ]\n    }"
        for page in pages
    )
    return (prefix + ',\n  "pages": [\n' + body + "\n  ]\n}\n").encode("utf-8")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    contents = encode(read_source(args.source))
    if args.check:
        if contents != TARGET.read_bytes():
            raise SystemExit("Pack differs from the source")
    else:
        TARGET.write_bytes(contents)
    print(sha256(contents).hexdigest())
