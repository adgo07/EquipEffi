"""Read conservative hydraulic-efficiency bands from JB/T 11916—2025 figures A.1–A.3."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path

import numpy as np
import pymupdf


STANDARDS = Path(__file__).resolve().parents[1] / "src/equipeffi/resources/standards"
OUTPUT = STANDARDS / "jbt11916_2025_annex_curves.json"
SOURCE_SHA256 = "e5642419f9dad06f4c7f29f26a8cd07dd342a348c9f445d2902b8455c2aa693e"
READING_ALLOWANCE = .45
SEGMENT_PIXELS = 12
FRAME_X = (183, 1286)

# 72 dpi page pixel coordinates and several independently identified vertical grid lines.
FIGURES = {
    "A.1": (21, (828, 1262), (70, 95), (50, 10000), {100: 328, 200: 472, 1000: 807, 3000: 1035}),
    "A.2": (22, (273, 707), (70, 90), (150, 60000), {300: 312, 1000: 533, 3000: 735, 8000: 916}),
    "A.3": (22, (1464, 1895), (70, 95), (100, 60000), {200: 303, 1000: 580, 3000: 770, 8000: 939}),
}


def guides_for_figures():
    centrifugal = json.loads((STANDARDS / "jbt11916_2025_centrifugal_basis.json").read_bytes())
    other = json.loads((STANDARDS / "jbt11916_2025_axial_mixed_annex.json").read_bytes())
    return {"A.1": centrifugal["flow_table"]["rows"],
            "A.2": other["axial"]["rows"], "A.3": other["mixed"]["rows"]}


def trace(pixels, figure, name, rows):
    _, (y_top, y_bottom), (eta_min, eta_max), (flow_min, flow_max), ticks = figure
    x_left, x_right = FRAME_X
    crop = pixels[y_top:y_bottom + 1, x_left:x_right + 1].astype(float)
    height, width = crop.shape
    scale_x = np.linspace(math.log(flow_min), math.log(flow_max), width)
    scale_y = np.linspace(eta_max, eta_min, height)
    # Calibrate the log axis against actual grid marks before reading the ink.
    for flow, printed_x in ticks.items():
        x = int(np.argmin(np.abs(scale_x - math.log(flow))))
        window = crop[:, x - 4:x + 5].mean(axis=0)
        if abs(x - 4 + int(np.argmin(window)) + x_left - printed_x) > 3 or min(window) >= 237:
            raise ValueError(f"{name} 图中 {flow} m³/h 的轴刻度位置与校准不一致")

    residual = np.median(crop, axis=1)[:, None] - crop
    grid_columns = np.where(np.median(crop, axis=0) < 235)[0]
    excluded = {x for grid in grid_columns for x in range(grid - 1, grid + 2)}
    edges = [*range(0, width - 1, SEGMENT_PIXELS), width - 1]
    segments = []
    for first, last in zip(edges, edges[1:]):
        branches = []
        padded = range(max(0, first - 4), min(width, last + 5))
        for column in (1, 2):
            guide_points = [(math.log(float(row[0])), float(row[column])) for row in rows if row[column] is not None
                            and not (name == "A.3" and column == 1 and row[0] == "3000")]
            guide_x, guide_y = zip(*guide_points, strict=True)
            observations = []
            for x in padded:
                if x in excluded or not guide_x[0] <= scale_x[x] <= guide_x[-1]:
                    continue
                # Neighboring table values help identify the right trace, but the output
                # spans the observed pixels themselves, including ambiguous nearby ink.
                expected = np.interp(scale_x[x], guide_x, guide_y)
                candidates = np.where((np.abs(scale_y - expected) <= 1.2) & (residual[:, x] >= 44))[0]
                if len(candidates):
                    observations.append((x, scale_y[candidates[-1]], scale_y[candidates[0]]))
            if len(observations) < 4 or observations[0][0] > first + 7 or observations[-1][0] < last - 7:
                branches.append(None)
                continue
            low = min(y for _, y, _ in observations) - READING_ALLOWANCE
            high = max(y for _, _, y in observations) + READING_ALLOWANCE
            branches.append([f"{math.floor(low * 100) / 100:.2f}", f"{math.ceil(high * 100) / 100:.2f}"])
        segments.append([*branches])

    if any(sum(segment[column] is not None for segment in segments) < len(segments) * .65 for column in (0, 1)):
        raise ValueError(f"{name} 曲线读数覆盖不足")
    return {"flow_edges_m3_h": [f"{math.exp(scale_x[x]):.8f}" for x in edges], "efficiency_bounds_percent": segments}


def build(pdf):
    data = {"standard": "JB/T 11916-2025", "source_sha256": SOURCE_SHA256,
            "reading_allowance_points": str(READING_ALLOWANCE), "figures": {}}
    guides = guides_for_figures()
    with pymupdf.open(pdf) as source:
        for name, figure in FIGURES.items():
            page = figure[0]
            pixmap = source[page - 1].get_pixmap(dpi=72, colorspace=pymupdf.csGRAY)
            pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width)
            data["figures"][name] = {"pdf_page": page, **trace(pixels, figure, name, guides[name])}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sha256(args.pdf.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise SystemExit("PDF 与已核查原件的 SHA-256 不一致")
    payload = build(args.pdf).encode("utf-8")
    if args.check:
        if payload != OUTPUT.read_bytes():
            raise SystemExit("图读包络与运行资源不一致")
    else:
        OUTPUT.write_bytes(payload)


if __name__ == "__main__":
    main()
