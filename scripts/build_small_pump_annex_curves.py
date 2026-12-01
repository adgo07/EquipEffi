"""Trace the GB/T 25409—2025 Annex A curves in the owner PDF."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re

import numpy as np
from PIL import Image
import pymupdf


ROOT = Path(__file__).resolve().parents[1]
RESOURCE = ROOT / "src/equipeffi/resources/standards/gbt25409_2025_small_pump_annex_a.json"
FLOW_TICKS = [1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 30, 40, 50, 60, 80, 100, 150, 200, 300]

# PDF page, embedded image index, printed x ticks, y limits, graph reading allowance in percentage points.
FIGURES = {
    "A.1": (30, 0, FLOW_TICKS + [400, 600, 800, 1000], 40, 90, "0.3"),
    "A.2": (31, 0, FLOW_TICKS, 35, 85, "0.3"),
    "A.3": (31, 1, [50, 60, 70, 80, 90, 100, 150, 200, 250, 300, 400, 500, 600, 800, 1000],
            70, 85, "0.15"),
    "A.4": (32, 0, [15, *range(20, 301, 10)], 0, 30, "0.5"),
    "A.5": (32, 1, list(range(250, 751, 25)), 0, 1.5, "0.02"),
    "A.6": (32, 2, [350, *range(400, 1601, 100)], 0, 5, "0.05"),
}


def runs(indices):
    return [group for group in np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1) if group.size]


def table_guides(annex):
    hydraulic = annex["hydraulic_efficiency"]
    corrections = annex["specific_speed_correction"]
    return {
        "A.1": {key: hydraulic["A.1"]["columns"][key] for key in ("lower", "upper")},
        "A.2": {"multistage": hydraulic["A.1"]["columns"]["multistage"]},
        "A.3": {"axial": hydraulic["A.2"]["columns"]["axial"]},
        **{figure: {"correction": corrections[str(index)]["points"]}
           for index, figure in enumerate(("A.4", "A.5", "A.6"), 1)},
    }


def trace(image, ticks, low, high, logarithmic, guide):
    dark = np.asarray(image.convert("L")) < 128
    rows = runs(np.flatnonzero(dark.sum(axis=1) > dark.shape[1] * .65))
    columns = runs(np.flatnonzero(dark.sum(axis=0) > dark.shape[0] * .60))
    if len(columns) != len(ticks) or len(rows) < 16:
        raise ValueError("原图网格线与已核轴刻度不一致")
    x_pixels = [group.mean() for group in columns]
    y_pixels = [group.mean() for group in rows]
    y_values = np.linspace(high, low, len(rows))
    x_values = np.log(ticks) if logarithmic else ticks
    guide_data = sorted((float(x), float(y)) for x, y in guide.items() if y is not None)
    guide_x, guide_y = zip(*guide_data, strict=True)
    samples = []
    for x in range(round(x_pixels[0]) + 5, round(x_pixels[-1]) - 4, 12):
        if any(abs(x - pixel) <= 3 for pixel in x_pixels):
            continue
        value = np.interp(x, x_pixels, x_values)
        if logarithmic:
            value = np.exp(value)
        if not (guide_x[0] <= value <= guide_x[-1]):
            continue
        expected = np.interp(value, guide_x, guide_y)
        candidates = []
        for group in runs(np.flatnonzero(dark[:, x])):
            if len(group) >= 6 and y_pixels[-1] + 4 >= group.mean() >= y_pixels[0] - 4:
                # Reverse y calibration: bitmap rows increase as plotted values decrease.
                measured = np.interp(group.mean(), y_pixels, y_values)
                candidates.append(measured)
        if not candidates:
            continue
        reading = min(candidates, key=lambda candidate: abs(candidate - expected))
        if abs(reading - expected) > (2.0 if logarithmic else (high - low) * .12):
            continue
        samples.append((x, value, reading))
    if len(samples) < 100:
        raise ValueError("曲线取样不足")
    return samples


def build_curves(pdf, annex):
    guides = table_guides(annex)
    result = {}
    with pymupdf.open(pdf) as document:
        for key, (page, image_index, ticks, low, high, allowance) in FIGURES.items():
            xref = document[page - 1].get_images()[image_index][0]
            image_bytes = document.extract_image(xref)["image"]
            image = Image.open(BytesIO(image_bytes))
            curves = {}
            for branch, guide in guides[key].items():
                samples = trace(image, ticks, low, high, page != 32, guide)
                curves[branch] = [[str(round(x, 6)), str(round(y, 4))] for _, x, y in samples]
            result[key] = {
                "pdf_page": page, "image_sha256": sha256(image_bytes).hexdigest(),
                "axis": {"x_ticks": ticks, "x_scale": "log" if page != 32 else "linear", "y_limits": [low, high]},
                "reading_allowance_points": allowance, "columns": curves,
            }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--check", action="store_true")
    arguments = parser.parse_args()
    annex = json.loads(RESOURCE.read_text(encoding="utf-8"))
    if sha256(arguments.pdf.read_bytes()).hexdigest() != annex["source_sha256"]:
        raise SystemExit("PDF 与已核查原件的 SHA-256 不一致")
    annex["figures"] = build_curves(arguments.pdf, annex)
    content = json.dumps(annex, ensure_ascii=False, indent=2) + "\n"
    content = re.sub(r'\[\n\s+"([\d.]+)",\n\s+"([\d.]+)"\n\s+\]', r'["\1", "\2"]', content)
    if arguments.check:
        if RESOURCE.read_text(encoding="utf-8") != content:
            raise SystemExit("曲线取样与运行资源不一致")
    else:
        RESOURCE.write_bytes(content.encode("utf-8"))


if __name__ == "__main__":
    main()
