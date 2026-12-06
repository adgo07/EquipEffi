"""设备无关的生命周期模型（Phase 4 G01）。

本模块只承载 **Workspace / Record 生命周期本身**的数据形状，刻意不认识任何设备：

- 不认识任何产品专属输入字段名（例如几何或工况点参数）；
- 不包含任何标准代码判定、等级、阈值或规则路由；
- 不导入 `equipeffi.domain` / `infrastructure` / `presentation`。

业务字段集合由**具体产品模块**声明并通过
`business_key_values()` 注入；本模块只负责"怎么算一个稳定指纹"，
不负责"哪些字段算业务字段"。

数据库形态：本模块的字段与 Phase 3 的 `records.sqlite` 列一一对应，
Phase 4 **不新增列、不新增迁移**。
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from decimal import Decimal
from hashlib import sha256
import json
from typing import Any

from .errors import LifecycleError

#: 指纹载荷中"缺失值"的规范化文本。Phase 3 起即为 `"None"`，不得改变，
#: 否则既有 Workspace 的指纹会漂移。
_MISSING = "None"

#: `payload` 中存放"哪些键参与业务指纹"的保留元数据键。
#:
#: 为什么必须随快照持久化：`WorkspaceSnapshot` 在**跨进程恢复**后（只从
#: `records.sqlite` 读回）必须能自建指纹，而 Phase 4 不允许新增数据库列 /
#: 新增迁移。若改用进程内的全局注册，指纹就会依赖"某个产品模块是否恰好被
#: import 过"——这是运行时耦合，且会让不同业务输入算出相同指纹。
#:
#: 因此业务键集合作为**已持久化的自描述元数据**存放在既有 JSON 载荷里：
#: 不新增列、不新增迁移、不依赖导入顺序、不依赖全局可变状态。
BUSINESS_KEYS_METADATA_KEY = "_business_keys"


def business_keys_metadata(keys: "tuple[str, ...]") -> dict[str, list[str]]:
    """构造随快照持久化的业务键元数据载荷片段。

    由产品模块在写 Workspace 时合并进 `payload`；生命周期层不自行决定字段清单。
    """

    return {BUSINESS_KEYS_METADATA_KEY: list(keys)}


def business_key_names(payload: dict[str, Any]) -> tuple[str, ...] | None:
    """从已持久化的载荷中读出业务键名；缺失时返回 `None`。

    **不猜测**：Phase 4 之前的历史快照没有这份元数据，而"哪些业务字段应当参与
    指纹"无法从载荷内容反推——载荷只记录了写入当时**非空**的字段，
    缺失字段应当计入 `"None"` 还是根本不属于该设备，从数据上无法区分。

    因此历史快照必须由拥有业务知识的调用方显式传入业务键；
    猜一个投影会静默改变历史指纹（已实测：会拒绝 Base 本可合法固化的
    `INSUFFICIENT_DATA` 草稿）。
    """

    recorded = payload.get(BUSINESS_KEYS_METADATA_KEY)
    if isinstance(recorded, (list, tuple)):
        return tuple(str(name) for name in recorded)
    return None


def snapshot_value(value: Any) -> Any:
    """以可持久化的形状保存快照，不将精确数值转为浮点数。"""
    if isinstance(value, Decimal):
        return str(value)
    if is_dataclass(value):
        return {field.name: snapshot_value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): snapshot_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [snapshot_value(item) for item in value]
    return value


def normalize_fingerprint_value(value: Any) -> str:
    """把单个业务字段规范化成指纹载荷里的稳定文本。

    这是**唯一**的取值规则；`PumpAnalysisRequest` 与 `WorkspaceSnapshot`
    必须共用它，不得各自维护一份。
    """

    return _MISSING if value is None else str(value)


def stable_fingerprint(values: dict[str, Any]) -> str:
    """对一组业务字段取稳定指纹。

    这是**唯一**的指纹算法：JSON（`ensure_ascii=False`、键排序、
    紧凑分隔符）→ UTF-8 → SHA-256 十六进制。
    """

    payload = {key: normalize_fingerprint_value(value) for key, value in values.items()}
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(blob.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class WorkspaceSnapshot:
    """可变草稿的持久化形状。

    `payload` 存放产品专属输入字段；生命周期层只把它当作不透明字典。
    """

    workspace_id: str
    standard_code: str
    device_type: str
    product_category: str
    rule_profile: str | None
    as_of: str
    payload: dict[str, Any]
    schema_version: int
    created_at_utc: str
    updated_at_utc: str
    #: 单调递增修订号；每次 save 都 +1。Finalize 用它拒绝"旧结果 + 新输入"。
    revision: int = 1

    def business_key_values(self, business_keys: tuple[str, ...]) -> dict[str, Any]:
        """按**调用方声明的**业务键集合取指纹输入。

        本方法刻意不认识任何具体字段名：`business_keys` 由产品模块提供，
        因此生命周期模型不构成第二处"业务字段清单"。
        """

        values: dict[str, Any] = {
            "product_category": self.product_category,
            "as_of": self.as_of,
        }
        for key in business_keys:
            values[key] = self.payload.get(key)
        return values

    def request_fingerprint(self, business_keys: tuple[str, ...] | None = None) -> str:
        """草稿当前输入的指纹；与 `PumpAnalysisRequest.request_fingerprint()` 同源。

        `business_keys` 省略时，使用**该快照自己持久化**的业务键元数据
        （`BUSINESS_KEYS_METADATA_KEY`），因此跨进程恢复不需要产品模块被导入，
        也不存在全局可变状态。

        Phase 4 之前的历史快照没有该元数据，此时**必须显式传入业务键**：
        缺失字段的语义无法从载荷反推，猜测会静默改变历史指纹。
        """

        keys = business_key_names(self.payload) if business_keys is None else business_keys
        if keys is None:
            raise LifecycleError(
                "该 Workspace 快照未记录业务键元数据（Phase 4 之前写入），"
                "无法自行重建指纹；请显式传入业务键。"
            )
        return stable_fingerprint(self.business_key_values(keys))


@dataclass(frozen=True)
class RecordSnapshot:
    """不可变正式记录的持久化形状。

    字段与 Phase 3 的 `record` 表列一一对应；Phase 4 未增删任何字段。
    """

    record_id: str
    workspace_id: str | None
    standard_code: str
    standard_version: str
    device_type: str
    product_category: str
    rule_profile: str | None
    as_of: str
    evaluation_status: str
    grade: str | None
    ui_conclusion: str
    input_snapshot: dict[str, Any]
    result_snapshot: dict[str, Any]
    reference_snapshot: dict[str, Any]
    ruleset_version: str
    calculator_version: str
    numeric_profile_id: str
    canonical_version: str
    canonical_package_hash: str
    result_contract_version: str
    schema_version: int
    created_at_utc: str
    finalized_at_utc: str


@dataclass(frozen=True)
class RecordQuery:
    """历史记录**查询条件**（M2）。

    存在的理由：此前 `RecordsPage` 先取最近 200 条再在界面里筛选，因此
    第 201 条以后的历史记录虽然存在数据库里，用户却永远搜不到。
    现在筛选条件下沉到 repository/SQL，界面只负责展示一页。

    这是**查询参数**，不是新的业务模型：字段全部来自 `record` 表既有列，
    不新增表、不新增列、不新增 migration。
    """

    #: 关键字：匹配展示的设备/项目名称、记录编号、类别、标准号或结论（不区分大小写）。
    keyword: str = ""
    #: 设备类别精确匹配；空串表示不限。
    product_category: str = ""
    #: `evaluation_status` 白名单；空元组表示不限。
    statuses: tuple[str, ...] = ()
    #: 评价日期前缀（`YYYY-MM-DD`）；空串表示不限。
    as_of_prefix: str = ""
    #: 每页条数（界面保持简单，默认 100）。
    limit: int = 100
    #: 偏移量，用于"加载更多"。
    offset: int = 0
    sort_column: str = ""
    descending: bool = False


@dataclass(frozen=True)
class RecordSummary:
    """列表展示所需的**轻量投影**。

    不传输完整快照JSON；项目/设备名称仅从保存的输入提取标量。
    打开某条记录时才用 `load_record` 取完整不可变快照。
    """

    record_id: str
    standard_code: str
    product_category: str
    as_of: str
    evaluation_status: str
    grade: str | None
    ui_conclusion: str
    finalized_at_utc: str
    display_name: str = ""
    equipment_no: str = ""
    location: str = ""


@dataclass(frozen=True)
class RecordPage:
    """一页历史记录 + 符合条件总数（用于"已显示 x / 共 y 条"）。"""

    records: tuple[RecordSummary, ...]
    total: int
    offset: int
    limit: int

    @property
    def has_more(self) -> bool:
        return self.offset + len(self.records) < self.total


@dataclass(frozen=True)
class BatchRecordSnapshot:
    """一次 Excel 批量评价的**总结**记录（Phase 8，Owner 规则 9/10）。

    刻意**不**是"多个单台 Record 的容器"：它只记录"这一次批次发生过什么"，
    逐设备详细结果保存在结果 Workbook。不得据此为每个数据行创建普通 Record。
    """

    batch_record_id: str
    standard_code: str
    device_type: str
    sheet_name: str
    evaluation_date: str
    source_workbook: str
    source_workbook_sha256: str
    source_file_name: str
    result_workbook: str | None
    result_workbook_sha256: str | None
    output_file_name: str
    template_id: str
    template_version: str
    template_sha256: str
    total_rows: int
    evaluated_count: int
    unevaluated_count: int
    invalid_count: int
    data_row_count: int
    total_quantity: int
    evaluated_quantity: int
    summary: dict[str, Any]
    app_version: str
    canonical_version: str
    numeric_profile_id: str
    schema_version: int
    created_at_utc: str
