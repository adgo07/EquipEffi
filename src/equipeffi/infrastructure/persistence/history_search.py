"""Shared literal search across single records and batch summaries."""
from __future__ import annotations

import re

from ...application.standard_runtime import standard_search_key


def history_predicate(keyword: str, fields: tuple[str, ...], *, sheets: str | None = None):
    """Only caller-owned SQL expressions enter the query. Bind all user text."""
    term = keyword.strip().lower()
    columns = (*fields, "standard_code") + ((sheets,) if sheets else ())
    clauses = [f"instr(lower({field}), ?) > 0" for field in columns]
    values = [term] * len(clauses)
    # Managers copy standard references from reports or type them without spaces.
    # Keep filenames, device IDs, % and _ literal.
    code = standard_search_key(term)
    if re.fullmatch(r"(?:gb(?:/t)?)?[0-9]{5}(?:-[0-9]{1,4})?", code):
        for field in ("standard_code", sheets):
            if field:
                compact = f"replace(replace(replace(lower({field}), ' ', ''), '—', '-'), '–', '-')"
                clauses.append(f"instr({compact}, ?) > 0")
                values.append(code)
    return "(" + " OR ".join(clauses) + ")", values
