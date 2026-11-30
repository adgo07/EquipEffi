"""An optional rated-efficiency route from matched manufacturer power data."""

from fractions import Fraction

RATED_ACTIVE_INPUT = "rated_active_input_power_kw"


def rated_efficiency_from_power(output_kw: Fraction, input_kw: Fraction) -> Fraction:
    """Compute percentage points exactly within the shared rated input range."""
    if not output_kw <= input_kw <= 100 * output_kw:
        raise ValueError("同点额定有功输入功率应为额定输出功率的1至100倍")
    return 100 * output_kw / input_kw


def rated_power_evidence(output_kw: Fraction, input_kw: Fraction, efficiency_pct: Fraction,
                         display_text: str) -> dict:
    def exact(value: Fraction, unit: str) -> dict[str, str]:
        return {"numerator": str(value.numerator), "denominator": str(value.denominator), "unit": unit}

    return {"output_power_kw": exact(output_kw, "kW"), "input_power_kw": exact(input_kw, "kW"),
            "efficiency_exact": exact(efficiency_pct, "percent_point"), "display_text": display_text}
