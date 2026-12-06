"""GB 19762-2025 离心泵评价器注册。"""

from collections.abc import Callable

from .evaluators.pump import ChemicalPumpEvaluator, WaterPumpEvaluator


EVALUATOR_FACTORIES: dict[str, Callable[[], WaterPumpEvaluator | ChemicalPumpEvaluator]] = {
    "pump_water": WaterPumpEvaluator,
    "pump_chemical": ChemicalPumpEvaluator,
}
