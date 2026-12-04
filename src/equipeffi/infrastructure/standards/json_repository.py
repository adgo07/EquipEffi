from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from decimal import Decimal
import importlib.resources as resources
from pathlib import Path
from typing import Any

from ...domain.common.enums import StandardDataStatus
from .pack_validator import StandardPackValidator


def repository_text_sha256(data: bytes) -> str:
    """仓库既有文本哈希规则：UTF-8 文本、CRLF→LF 归一后 SHA-256（大写十六进制）。

    与已记录的 Golden / Canonical 仓库文本哈希口径保持一致。
    """

    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest().upper()


def canonical_source_sha256(path: Path) -> str:
    """对实际 Canonical 源文件计算 SHA-256（不改写文件内容）。"""

    return repository_text_sha256(Path(path).read_bytes())


class StandardPackError(RuntimeError):
    pass


class JsonStandardRepository:
    """仅按显式清单加载标准包，避免目录扫描误加载历史文件。"""

    FORBIDDEN_PMSM_NAMES = {"motor_pmsm.json"}
    PMSM_PACK_ID = "gb30253_2024_pdf_verified_v1"

    def __init__(self, root: str | Path, manifest: str | Path | None = None):
        self.root = Path(root).resolve()
        manifest_path = Path(manifest) if manifest is not None else self.root / "src/equipeffi/standard_manifest.json"
        self.manifest_path = manifest_path.resolve()
        self._package_resource_root = None
        try:
            try:
                text = self.manifest_path.read_text(encoding="utf-8")
            except (FileNotFoundError, NotADirectoryError):
                if manifest is not None:
                    raise
                # A wheel or zipapp may only expose the default manifest as a package resource.
                self._package_resource_root = resources.files("equipeffi")
                manifest_resource = self._package_resource_root.joinpath("standard_manifest.json")
                text = manifest_resource.read_text(encoding="utf-8")
            payload = json.loads(text)
        except (OSError, UnicodeError, ModuleNotFoundError, json.JSONDecodeError) as exc:
            raise StandardPackError(f"无法读取标准清单 {self.manifest_path}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("packs"), list):
            raise StandardPackError(f"标准清单 {self.manifest_path} 的 packs 必须为列表")
        self._entries = {}
        for index, entry in enumerate(payload["packs"]):
            location = f"{self.manifest_path} packs[{index}]"
            if not isinstance(entry, dict):
                raise StandardPackError(f"标准清单 {location} 必须是对象")
            for key in ("device_type", "pack_id", "source"):
                if not isinstance(entry.get(key), str) or not entry[key].strip():
                    raise StandardPackError(f"标准清单 {location} 的 {key} 必须是非空文本")
            device_type = entry["device_type"]
            if device_type in self._entries:
                raise StandardPackError(f"标准清单 {location} 重复登记设备 {device_type}")
            self._entries[device_type] = entry
        self._validator = StandardPackValidator()
        # Cache only fully validated packs, separately for each device profile.
        # Water and chemical pumps share a source file but validate different sections.
        self._pack_cache: dict[str, dict[str, Any]] = {}

    def get_pack(self, device_type: str, pack_id: str | None = None) -> dict[str, Any]:
        if device_type not in self._entries:
            raise KeyError(f"未配置设备标准包: {device_type}")
        entry = self._entries[device_type]
        if pack_id and pack_id != entry["pack_id"]:
            raise KeyError(f"设备{device_type}未配置标准包{pack_id}")
        if self._package_resource_root is not None:
            source = self._package_resource_root.joinpath(*str(entry["source"]).replace("\\", "/").split("/"))
        else:
            source = (self.manifest_path.parent / entry["source"]).resolve()
        if device_type == "motor_pmsm":
            if source.name in self.FORBIDDEN_PMSM_NAMES or entry["pack_id"] != self.PMSM_PACK_ID:
                raise StandardPackError("已拒绝加载旧永磁同步电机标准数据")
            lowered = str(source).lower()
            if "重新整理" in lowered or "standards2" in lowered or "粗校对" in lowered:
                raise StandardPackError("永磁同步电机只能加载本轮PDF独立重建包")
        if self._package_resource_root is None:
            try:
                source.relative_to(self.root)
            except ValueError as exc:
                raise StandardPackError(f"标准包越出允许根目录: {source}") from exc
        try:
            source_exists = source.is_file()
        except OSError as exc:
            raise StandardPackError(f"无法访问标准包文件: {source}") from exc
        if not source_exists:
            status = str(entry.get("status", StandardDataStatus.EXTRACTED.value))
            if status.casefold() == StandardDataStatus.ACTIVE.value:
                raise StandardPackError(f"正式启用的标准包文件不存在: {source}")
            return {
                "pack_id": entry["pack_id"],
                "device_type": device_type,
                "status": status,
                "unavailable_reason": entry.get("unavailable_reason", "标准数据文件不存在"),
            }
        # M3-G1：同一实例内同一标准包只读一次；命中缓存时只做 deepcopy。
        cached = self._pack_cache.get(device_type)
        if cached is None:
            cached = self._load_pack(device_type, entry, source)
            self._pack_cache[device_type] = cached
        # 恒返回 deepcopy：这是本轮的硬约束，调用方修改返回值不得污染缓存，
        # 也不得影响下一次 get_pack（改成返回共享 dict 属于后续独立决策）。
        return deepcopy(cached)

    def _load_pack(self, device_type: str, entry: dict[str, Any],
                   source: Path) -> dict[str, Any]:
        """首次访问：read → parse → validate → SHA-256，返回组装完成的快照。

        只在完成校验后返回；校验失败时抛错且**不写入缓存**，
        因此后续访问仍会重新读取并再次明确失败，不会把失败静默缓存成成功。
        """

        # Pump formula coefficients and table boundaries are decimal source
        # literals.  Keep their JSON lexemes exact instead of first parsing
        # them as binary floats; other packages retain their historical loader.
        try:
            raw = source.read_bytes()
            parse_float = Decimal if device_type in {"pump_water", "pump_chemical"} else float
            data = json.loads(raw.decode("utf-8"), parse_float=parse_float)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise StandardPackError(f"无法读取或解析标准包文件 {source}: {exc}") from exc
        if not isinstance(data, dict):
            raise StandardPackError(f"标准包 JSON 顶层必须是对象: {source}")
        data["pack_id"] = entry["pack_id"]
        data["device_type"] = device_type
        data["status"] = entry.get("status", StandardDataStatus.NORMALIZED.value)
        data["data_version"] = entry.get("data_version", entry["pack_id"])
        data["source_file"] = entry.get("source_file", str(source))
        # 注入实际 Canonical 源的 SHA-256（UTF-8、CRLF→LF）。这是业务真值来源
        # 的客观指纹，供 Record 固化与审计；不得用 commit SHA 或空值冒充。
        data["pack_hash"] = repository_text_sha256(raw)
        issues = self._validator.validate(data)
        if issues:
            raise StandardPackError(f"标准包{device_type}结构校验失败：{'；'.join(issues)}")
        if device_type == "boiler":
            # Keep legacy table identities available for historical trace consumers.
            # All new decisions use the same source as the product service.
            from .boiler_repository import load_boiler_pack

            data["calculator_pack"], data["calculator_pack_hash"] = load_boiler_pack()
        return data

    def find(self, device_type: str, criteria: dict[str, Any]) -> list[dict[str, Any]]:
        pack = self.get_pack(device_type)
        rows = pack.get("records") or pack.get("rows") or []
        return [row for row in rows
                if all(row.get(key) == expected for key, expected in criteria.items())]

    def list_packs(self) -> tuple[dict[str, Any], ...]:
        return tuple(deepcopy(item) for item in self._entries.values())
