"""Convert checked JB/T 10608—2017 original scan coordinates to curve samples."""

import argparse
from bisect import bisect_left
from decimal import Decimal, localcontext
from hashlib import sha256
import json
from pathlib import Path
import re

import pymupdf


SOURCE_SHA256 = "eb7d34d0c56f435ad3775f175b5179c1d805219ce0d8f8392b97137360a49c91"
DESTINATION = Path(__file__).resolve().parents[1] / (
    "src/equipeffi/resources/standards/jbt10608_2017_annex_curves.json"
)
PAGE = 16
ALLOWANCE = "1.5"
FIGURES = {
    "A.1": {
        "variant": "蜗壳式",
        "flow_marks": [(182, 3), (290, 10), (388, 30), (496, 100), (591, 300), (696, 1000),
                       (819, 3000), (905, 6000), (962, 10000), (1016, 16000)],
        "efficiency_marks": [(642, 95), (965, 20)],
        "curve": [(182, 873), (222, 859), (262, 845), (302, 831), (342, 818), (382, 805),
                  (422, 792), (462, 780), (502, 768), (542, 757), (582, 746), (622, 738),
                  (662, 731), (702, 724), (742, 718), (782, 713), (819, 709), (850, 706),
                  (880, 703), (905, 701), (938, 699), (962, 698), (999, 697), (1016, 697)],
    },
    "A.2": {
        "variant": "导叶式",
        "flow_marks": [(181, 30), (288, 90), (405, 300), (560, 950), (627, 1700), (692, 2900),
                       (778, 5600), (853, 10100), (916, 17300), (981, 28100), (1027, 39000)],
        "efficiency_marks": [(1064, 95), (1397, 20)],
        "curve": [(181, 1244), (221, 1235), (261, 1227), (301, 1218), (341, 1210), (381, 1202),
                  (421, 1193), (461, 1186), (501, 1179), (541, 1172), (581, 1166), (621, 1161),
                  (661, 1157), (701, 1154), (741, 1150), (781, 1147), (821, 1144), (861, 1142),
                  (901, 1139), (941, 1136), (981, 1134), (1005, 1132), (1027, 1132)],
    },
}


def calibrated_flow(pixel, marks):
    index = bisect_left(marks, (pixel,))
    if marks[index][0] == pixel:
        return Decimal(marks[index][1])
    x0, q0 = marks[index - 1]
    x1, q1 = marks[index]
    with localcontext() as context:
        context.prec = 40
        return (Decimal(q0).ln() + (Decimal(q1).ln() - Decimal(q0).ln()) *
                Decimal(pixel - x0) / (x1 - x0)).exp()


def calibrated_efficiency(pixel, marks):
    (y0, eta0), (y1, eta1) = marks
    return Decimal(eta0) + Decimal(eta1 - eta0) * (pixel - y0) / (y1 - y0)


def build(pdf):
    if sha256(pdf.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("PDF 与已复核的原件 SHA-256 不一致")
    with pymupdf.open(pdf) as document:
        page_image, = document[PAGE - 1].get_image_info(xrefs=True)
        if (page_image["width"], page_image["height"]) != (1140, 1599):
            raise ValueError("附录 A 图幅的原始尺寸已变化")
        image = document.extract_image(page_image["xref"])["image"]
    figures = {}
    for figure, source in FIGURES.items():
        marks = source["flow_marks"]
        # Keep the printed marks in the output for independent calibration checks.
        points = sorted(set(x for x, _ in source["curve"]) | {x for x, _ in marks})
        path = source["curve"]
        readings = []
        for x in points:
            right = bisect_left(path, (x,))
            x1, y1 = path[right]
            x0, y0 = path[max(0, right - 1)]
            y = y1 if x1 == x0 else y0 + Decimal(y1 - y0) * (x - x0) / (x1 - x0)
            flow = calibrated_flow(x, marks)
            eta = calibrated_efficiency(y, source["efficiency_marks"])
            readings.append([f"{flow:.6f}", f"{eta:.4f}"])
        figures[source["variant"]] = {
            "number": figure, "reading_allowance_points": ALLOWANCE,
            "flow_marks": marks, "efficiency_marks": source["efficiency_marks"],
            "points": readings,
        }
    return {"standard": "JB/T 10608-2017", "source_sha256": SOURCE_SHA256, "pdf_page": PAGE,
            "embedded_image_sha256": sha256(image).hexdigest(), "figures": figures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    data = json.dumps(build(options.pdf), ensure_ascii=False, indent=2) + "\n"
    data = re.sub(r'\[\n\s+("[\d.]+"|\d+),\n\s+("[\d.]+"|\d+)\n\s+\]',
                  r'[\1, \2]', data)
    if options.check:
        if DESTINATION.read_text(encoding="utf-8") != data:
            raise SystemExit("附录 A 曲线资源与已复核原页取点不一致")
    else:
        DESTINATION.write_bytes(data.encode("utf-8"))


if __name__ == "__main__":
    main()
