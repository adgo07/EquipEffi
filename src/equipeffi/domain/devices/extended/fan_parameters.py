"""GB 19761—2020 风机查表量的基础参数计算。"""

from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from fractions import Fraction


# π is strictly between these consecutive decimals. The interval is used for
# comparison only. The exact rational positive ns**4 preserves the ordering of ns.
_PI_DECIMAL = "3.14159265358979323846264338327950288419716939937510582097494459230781640628620899"
_PI_LOW = Fraction(_PI_DECIMAL)
_PI_HIGH = _PI_LOW + Fraction(1, 10 ** len(_PI_DECIMAL.split(".")[1]))
_DISPLAY_CONTEXT = Context(prec=14, rounding=ROUND_HALF_EVEN)
_NS_FACTOR = Fraction("5.54")
_NS_PRESSURE_FACTOR = Fraction("1.2")


class IndeterminatePressureBand(ValueError):
    """The certified interval for ψ straddles a table boundary."""


@dataclass(frozen=True)
class CentrifugalParameters:
    psi_times_pi_squared: Fraction
    specific_speed_fourth_power: Fraction

    def pressure_coefficient_in_band(self, interval):
        lower, _, upper, _ = interval
        # A positive rational divided by π² cannot equal any rational endpoint.
        psi_low = self.psi_times_pi_squared / _PI_HIGH**2
        psi_high = self.psi_times_pi_squared / _PI_LOW**2
        if (lower is not None and psi_high <= Fraction(lower)
                or upper is not None and psi_low >= Fraction(upper)):
            return False
        if (lower is None or psi_low >= Fraction(lower)) and (upper is None or psi_high <= Fraction(upper)):
            return True
        raise IndeterminatePressureBand

    def displayed_values(self):
        with localcontext(_DISPLAY_CONTEXT):
            pi = Decimal(_PI_DECIMAL)
            psi = _decimal(self.psi_times_pi_squared) / pi**2
            speed = _decimal(self.specific_speed_fourth_power).sqrt().sqrt()
            return {"pressure_coefficient": str(psi), "specific_speed": str(speed)}


def _decimal(value):
    return Decimal(value.numerator) / Decimal(value.denominator)


def selection_display(value):
    with localcontext(_DISPLAY_CONTEXT):
        return format(_decimal(value), ".8g")


def _log1p_bounds(x):
    # Bound ln(1+x) using monotonicity and Decimal's correctly rounded ln.
    # For tiny x the integral bounds avoid cancellation at 1+x.
    if x < Fraction(1, 10**70):
        return x / (1 + x), x
    with localcontext(Context(prec=90)):
        arg = _decimal(1 + x)
        return (Fraction(arg.next_minus().ln().next_minus()),
                Fraction(arg.next_plus().ln().next_plus()))


def compressibility_bounds(pressure, inlet_absolute, flow_m3h, impeller_kw, kappa):
    x = pressure / inlet_absolute
    z = (kappa - 1) / kappa * impeller_kw * 3600000 / (flow_m3h * inlet_absolute)
    if x == z:
        return Fraction(1), Fraction(1)
    xl, xh = _log1p_bounds(x)
    zl, zh = _log1p_bounds(z)
    return xl * z / (x * zh), xh * z / (x * zl)


def centrifugal_parameters(*, tip_diameter_mm, shaft_speed_rpm, inlet_flow_m3h,
                           total_pressure_pa, inlet_density, compressibility_factor, double_suction):
    """Equations (5) and (6)/(7), with explicit conversion of input units."""
    corrected_pressure_per_density = total_pressure_pa * compressibility_factor / inlet_density
    tip_speed_per_pi = tip_diameter_mm * shaft_speed_rpm / 60_000
    flow_per_inlet = inlet_flow_m3h / (7200 if double_suction else 3600)
    psi_times_pi_squared = corrected_pressure_per_density / tip_speed_per_pi**2
    speed_fourth = ((_NS_FACTOR * shaft_speed_rpm)**4 * flow_per_inlet**2
                    / (_NS_PRESSURE_FACTOR * corrected_pressure_per_density)**3)
    return CentrifugalParameters(psi_times_pi_squared, speed_fourth)
