"""Reviewed source identifier for the GB 19762 pump calculator.

The value is a source fingerprint maintained with a unit test. It is not
computed at runtime, so packaged applications do not need to ship Python source.
"""

PUMP_CALCULATOR_SOURCE_FILES: tuple[str, ...] = (
    "src/equipeffi/application/services/centrifugal_pump_analysis_service.py",
    "src/equipeffi/application/result_projection.py",
    "src/equipeffi/domain/common/enums.py",
    "src/equipeffi/domain/common/models.py",
    "src/equipeffi/domain/evaluation/decimal_math.py",
    "src/equipeffi/domain/evaluation/device_evaluators.py",
    "src/equipeffi/domain/evaluation/device_types.py",
    "src/equipeffi/domain/evaluation/evaluator_registry.py",
    "src/equipeffi/domain/evaluation/evaluators/pump.py",
    "src/equipeffi/domain/evaluation/evaluators/shared.py",
    "src/equipeffi/domain/evaluation/grading.py",
    "src/equipeffi/application/services/pump_release_gate.py",
)

PUMP_CALCULATOR_VERSION = (
    "pump-calculator:sha256:08cc28eaedd71159cd72a4d1f987323d175177a502927937105fc6bc0cb31613"
)
