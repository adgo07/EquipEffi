"""锅炉 O 条件输入来源，兼容旧结果 S 列标记。"""
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json

MARKER = "EQUIPEFFI_BOILER_ROW_V1:"
CONFIG_SHEET = "配置"
CONFIG_COLUMN = "LZ"
CONFIG_MARKER = "EQUIPEFFI_BOILER_SOURCES_V1"
_CELL_CHUNK = 15000  # Excel cell limit is 32,767 UTF-16 code units.
CONTEXT_KEYS = ("device_name", "model", "location", "efficiency_pct", "category_id", "fuel", "rated_capacity", "rated_pressure_mpa", "qnet_kj_kg", "vdaf_pct")
_NUMERIC_CONTEXT_KEYS = {"efficiency_pct", "rated_capacity", "rated_pressure_mpa", "qnet_kj_kg", "vdaf_pct"}


def context(values):
    return {k: str(values.get(k) or "") for k in CONTEXT_KEYS}


def encode_source(source):
    text = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return MARKER + json.dumps({"facts": source, "sha256": sha256(text.encode()).hexdigest()}, ensure_ascii=False, separators=(",", ":"))


def decode_source(note):
    if MARKER not in str(note):
        return None
    try:
        item = json.loads(str(note).split(MARKER, 1)[1])
        text = json.dumps(item["facts"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if not isinstance(item["facts"], dict) or item["sha256"] != sha256(text.encode()).hexdigest():
            return None
        return item["facts"]
    except (TypeError, ValueError, KeyError):
        return None


def encode_config_sources(sources):
    data = "\n".join(f"{row}\t{encode_source(source)}" for row, source in sorted(sources.items()))
    return {1: CONFIG_MARKER} | {index // _CELL_CHUNK + 2: data[index:index + _CELL_CHUNK]
                                for index in range(0, len(data), _CELL_CHUNK)}


def _comparison_number(value):
    text = str(value if value is not None else "")
    try:
        number = Decimal(text)
    except InvalidOperation:
        return text
    return number if number.is_finite() else text


def _context_key(values):
    canonical = context(values)
    return tuple(_comparison_number(canonical[key]) if key in _NUMERIC_CONTEXT_KEYS else canonical[key]
                 for key in CONTEXT_KEYS)


class ConfigSources:
    def __init__(self, cells):
        self.active = cells.get(1) == CONFIG_MARKER
        self.rows = {}
        self.contexts = {}
        self.previous_outputs = set()
        if not self.active:
            return
        body = "".join(str(cells[row]) for row in sorted(cells) if row > 1)
        for entry in body.split("\n"):
            row, _, marker = entry.partition("\t")
            facts = decode_source(marker)
            if row.isascii() and row.isdecimal() and facts and isinstance(facts.get("context"), dict):
                self.rows[int(row)] = facts
                self.contexts.setdefault(_context_key(facts["context"]), []).append(facts)
                self.previous_outputs.add(_comparison_number(facts.get("o_output")))

    def previous(self, row, values, raw_o):
        candidates = self.contexts.get(_context_key(values), ())
        if len(candidates) == 1:
            return candidates[0]
        actual = _comparison_number(raw_o)
        matching = [item for item in candidates if _comparison_number(item.get("o_output")) == actual]
        if matching:
            variants = {(item.get("o_kind"), str(item.get("design_input"))) for item in matching}
            return matching[0] if len(variants) == 1 else None
        # Detect an earlier output carried along with an edited/reordered row.
        if actual in self.previous_outputs:
            return None
        if candidates:
            return candidates[0]  # The supplied value differs from all recorded outputs.
        return self.rows.get(row)


def resolve_design_input(values, raw_o, note, *, has_outputs, is_result_workbook,
                         row_number=None, config_sources=None):
    """返回原词法设计值及来源状态；不拿普通输出充当输入。"""
    previous = (config_sources.previous(row_number, values, raw_o) if config_sources and config_sources.active
                else decode_source(note))
    if previous is not None:
        same = _context_key(previous.get("context") or {}) == _context_key(values)
        unchanged_o = _comparison_number(raw_o) == _comparison_number(previous.get("o_output"))
        if same and previous.get("o_kind") == "DESIGN_INPUT" and unchanged_o:
            return previous.get("design_input", ""), "DESIGN_INPUT"
        # 明确改变O表示补录；不接受与旧输出相同的残留值。
        if not unchanged_o and raw_o not in (None, ""):
            return raw_o, "DESIGN_INPUT"
        return "", "SOURCE_AMBIGUOUS"
    if has_outputs or is_result_workbook or MARKER in str(note) or (config_sources and config_sources.active):
        return "", "SOURCE_AMBIGUOUS"
    return raw_o, "DESIGN_INPUT"
