"""Shared current input contract for the three motor standards."""
from dataclasses import replace

from .input_contract import MotorInputField
from .rated_efficiency import RATED_ACTIVE_INPUT
from ..motor_hv.input_contract import MotorProductInputContract as V4MotorInputContract
from ..motor_pmsm.input_contract import BRANCHES, COOLING_CODES

MOTOR_V5_REVISION = "motor-input.v5"
RATED_ACTIVE_INPUT_FIELD = MotorInputField(RATED_ACTIVE_INPUT, "同点额定有功输入功率", "kW")


def _with_power_route(category, fields):
    if not fields or category == "ac_fan_brushless_dc":
        return fields
    efficiency_index = next(index for index, field in enumerate(fields) if field.field_id == "rated_efficiency_pct")
    return (*fields[:efficiency_index], replace(fields[efficiency_index], required=False),
            RATED_ACTIVE_INPUT_FIELD, *fields[efficiency_index + 1:])


class MotorProductInputContract(V4MotorInputContract):
    categories = V4MotorInputContract.categories[:-2] + tuple(
        branch.category for branch in BRANCHES.values()) + V4MotorInputContract.categories[-2:]

    @staticmethod
    def historical_workbook_fields(category):
        return BRANCHES[category].fields if category in BRANCHES else V4MotorInputContract.visible_fields(category)

    @staticmethod
    def visible_fields(category):
        return _with_power_route(category, MotorProductInputContract.historical_workbook_fields(category))

    @staticmethod
    def snapshot_fields(category, values):
        fields = (BRANCHES[category].fields if category in BRANCHES else
                  V4MotorInputContract.snapshot_fields(category, values))
        return _with_power_route(category, fields) if RATED_ACTIVE_INPUT in values else fields

    @staticmethod
    def options(category, field):
        if category in BRANCHES:
            return tuple((code, code) for code in COOLING_CODES) if (
                field == "cooling_method" and BRANCHES[category].high_voltage) else ()
        return V4MotorInputContract.options(category, field)

    @staticmethod
    def scope_hint(category):
        if category in BRANCHES:
            return BRANCHES[category].scope_hint
        return V4MotorInputContract.scope_hint(category)


MOTOR_PRODUCT_INPUT_CONTRACT = MotorProductInputContract()
