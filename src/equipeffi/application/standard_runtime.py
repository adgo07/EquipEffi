"""Offline product analysis services and their effective standard capabilities."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from unicodedata import normalize

# Scope is the accepted product mapping for each edition (heat treatment: chapter 7).
SUPPORTED_EXTENDED_STANDARDS = frozenset({
    "GB 19761-2020", "GB 28381-2026", "GB 32030-2022",
    "GB 19577-2024", "GB 21454-2021", "GB/T 36561-2018",
    "GB 19576-2019", "GB 37479-2019", "GB 29541-2013",
})


def extended_support_status(code: str) -> str:
    return "SUPPORTED" if code in SUPPORTED_EXTENDED_STANDARDS else "IMPLEMENTED"


# Product support describes the available implementation, independently of a grade.
STANDARD_SUPPORT_LABELS = {"SUPPORTED": "正式支持", "IMPLEMENTED": "测试支持"}


if TYPE_CHECKING:
    from .services.boiler_analysis_service import BoilerAnalysisService
    from .services.centrifugal_pump_analysis_service import CentrifugalPumpAnalysisService
    from .services.compressor_analysis_service import CompressorAnalysisService
    from .services.extended_analysis import ExtendedAnalysisService
    from .services.motor_product_service import MotorProductService
    from .services.record_history_service import BatchRecordHistoryService, RecordHistoryService
    from .services.transformer_analysis_service import TransformerAnalysisService


def standard_search_key(text: str) -> str:
    # 企业台账中的标准号常省略空格，或使用全角字母、数字和不同的连接号。
    text = normalize("NFKC", text).casefold().replace("—", "-").replace("–", "-")
    return "".join(text.split())


def resolve_registered_code(code: str, registered: Iterable[str]) -> str:
    def key(value: str) -> str:
        return "".join(value.upper().split()).replace("—", "-").replace("–", "-")

    normalized = key(code)
    matches = [value for value in registered
               if normalized in (key(value), key(value).rsplit("-", 1)[0])]
    if len(matches) != 1:
        raise ValueError(f"未登记的标准或需要明确版本：{code}")
    return matches[0]


@dataclass(frozen=True)
class StandardCapability:
    display_code: str
    device: str
    support_status: str
    enabled: bool
    available: bool
    reason: str = ""
    overview: dict[str, Any] = field(default_factory=dict)

    @property
    def standard_code(self) -> str:
        return self.display_code.rsplit("-", 1)[0].replace(" ", "")

    @property
    def version(self) -> str:
        return self.display_code.rsplit("-", 1)[1]

    @property
    def profile_count(self) -> int:
        """Count available product profiles; a shared standard can provide multiple scopes."""
        if not self.available:
            return 0
        return len(self.overview.get("scopes", ())) or 1


@dataclass(frozen=True)
class StandardRuntime:
    capabilities: tuple[StandardCapability, ...]
    records: RecordHistoryService
    batch_records: BatchRecordHistoryService
    pump: CentrifugalPumpAnalysisService | None
    transformer: TransformerAnalysisService | None
    motor: MotorProductService | None
    compressor: CompressorAnalysisService | None
    boiler: BoilerAnalysisService | None
    extended: ExtendedAnalysisService | None
    reject_disabled_motor: bool
    _services: Mapping[str, Any] = field(repr=False)

    def capability_snapshot(self) -> list[dict[str, Any]]:
        """Return detached, JSON-compatible diagnostics for non-UI adapters."""
        result = []
        for item in self.capabilities:
            entry = dict(deepcopy(item.overview), standard_code=item.display_code, version=item.version,
                         device=item.device, scope_status="IN_V1", support_status=item.support_status,
                         enabled=item.enabled, available=item.available, reason=item.reason)
            if item.enabled and not item.available:
                entry["error"] = item.reason
            result.append(entry)
        return result

    def capability_for(self, code: str) -> StandardCapability:
        registered = {item.display_code: item for item in self.capabilities}
        return registered[resolve_registered_code(code, registered)]

    def service_for(self, code: str):
        """Return the registered analysis service or raise with its diagnostic."""
        capability = self.capability_for(code)
        if not capability.available:
            raise RuntimeError(f"{capability.display_code} {capability.reason}")
        return self._services[capability.display_code]

    @property
    def ready(self) -> bool:
        enabled = [item for item in self.capabilities if item.enabled]
        return bool(enabled) and all(item.available for item in enabled)
