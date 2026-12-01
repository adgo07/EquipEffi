"""为人工复验导出全设备输入工作簿和独立的逐行预期，回读软件结果逐格比对。"""
import argparse
from collections import Counter
from contextlib import closing
import csv
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract, is_retained_field
from equipeffi.infrastructure.excel.ooxml_reader import OOXMLWorkbook
from equipeffi.infrastructure.excel.worksheet_patch import column_number, split_reference
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from tests.test_all_standard_batch_matrix import BASE_ROWS
from tests.test_extended_product_flow import BASIC_CENTRIFUGAL_FAN, CASES
from tests.test_large_sewage_pump_product_points import application_cases
from tests.test_legacy_four_standard_boundary_workbook import LegacyFourStandardBoundaryWorkbook
from tools.build_v61_transformer_template import _parse_xml, _set_inline, _tag, _xml_bytes


STANDARDS = ("GB 19762—2025", "GB 20052—2024", "GB 18613—2020", "GB 30254—2024", "GB 30253—2024",
             "GB 19153—2019", "GB 24500—2020")
MORE = (
    # GB 19761 表4首机号末压力段、§4 b) 5) 的独立限值。
    ("centrifugal_fan_external_rotor", "外转子直联前向多翼机组，表4效率40%恰达二级", "2级",
     dict(fan_motor="三相单速且低于6极", double_suction="否", fan_single_stage="是",
          size_number=2, fan_tip_diameter_mm=200, fan_shaft_speed_rpm=1450, fan_inlet_flow_m3h=1080,
          fan_total_pressure_pa=400, fan_inlet_density_kg_m3="1.2", fan_compressibility_factor=1,
          unit_efficiency="40.00")),
    ("axial_fan", "轴流风机运行中动叶可调，无进口箱和扩散筒，89.5%恰达一级", "1级",
     dict(fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="是", reversible="否",
          fan_efficiency="89.50")),
    # GB 28381 表2～5采用原表点，螺杆采用附录A.2的双线性插值工况。
    ("blower_axial", "轴流鼓风机进口流量60000 m³/h，表2多变效率84.30%恰达二级", "2级",
     dict(medium_use="一般用途空气", inlet_flow=60000, discharge_pressure=30, polytropic_efficiency="84.30")),
    ("blower_suspended", "悬浮支撑离心鼓风机进口流量500 m³/h，表3整机效率70.19%恰达一级", "1级",
     dict(medium_use="一般用途空气", inlet_flow=500, discharge_pressure=30, overall_efficiency="70.19")),
    ("blower_roots_positive", "单级正压罗茨鼓风机表4，1 m³/min和9.8 kPa，二级单位容积能耗等号", "2级",
     dict(medium_use="一般用途空气", standard_flow=1, pressure_rise="9.8", inlet_temperature=45,
          specific_energy="32.40")),
    ("blower_roots_negative", "单级负压罗茨鼓风机表5，1 m³/min和14.7 kPa，二级单位容积能耗等号", "2级",
     dict(medium_use="一般用途空气", standard_flow=1, pressure_rise="14.7", inlet_temperature=45,
          specific_energy="40.95")),
    ("blower_screw", "单级螺杆鼓风机附录A.2，9.5 m³/min和124.11 kPa按四个源点插值", "2级",
     dict(medium_use="一般用途空气", standard_flow="9.5", pressure_rise="124.11", specific_energy=195)),
    ("unitary_ac", "通讯基站专用机按COP判级", "1级", dict(category="通讯基站", cop="3.20")),
    ("unitary_ac", "监察台账普通风冷单冷机2.4 kW，缺静压也已排除范围", "不在范围",
     dict(category="普通风冷单冷", cooling_capacity_w=2400)),
    ("unitary_ac", "普通水冷机刚高于14 kW", "3级",
     dict(category="普通水冷", cooling_capacity_w="14000.01", static_pressure_pa=0, iplv=4)),
    ("duct_ac", "水冷风管机恰14 kW", "3级", dict(category="风管送风机组 / 水冷式", static_pressure_pa=25,
                                                cooling_capacity_w=14000, iplv="3.40")),
    ("multi_split_ac", "表1小容量单冷，SEER一级、EERmin二级", "2级",
     dict(category="风冷单冷", cooling_capacity_w=14000, seer="5.50", eer_min="2.90")),
    ("multi_split_ac", "表1小容量单冷，EERmin低于全部等级", "未达3级",
     dict(category="风冷单冷", cooling_capacity_w=14000, seer="5.50", eer_min="2.09")),
    ("multi_split_ac", "现场铭牌90 kW、APF 4.45，按表2大容量行", "1级",
     dict(category="风冷热泵", cooling_capacity_w=90000, apf="4.45")),
    ("multi_split_ac", "现场铭牌28 kW、APF 4.75，表2等号归低容量档", "2级",
     dict(category="风冷热泵", cooling_capacity_w=28000, apf="4.75")),
    ("multi_split_ac", "现场铭牌56 kW、APF 4.75，按表2对应容量档", "1级",
     dict(category="风冷热泵", cooling_capacity_w=56000, apf="4.75")),
    ("multi_split_ac", "低温机−20℃工况COP未达到表4底线", "未达3级",
     dict(category="低环境温度空气源", heating_capacity_w=18000, hspf="3.4", cop_minus12="2.20", cop_minus20="1.79")),
    ("heat_pump_water_heater", "低温一次加热小于10 kW", "1级",
     dict(heat_source="空气源", unit_type="低温型", heating_method="一次加热", heating_capacity_kw="9.99", cop="3.80")),
    ("heat_pump_water_heater", "低温一次加热恰10 kW", "2级",
     dict(heat_source="空气源", unit_type="低温型", heating_method="一次加热", heating_capacity_kw=10, cop="3.80")),
    ("heat_pump_chiller", "表1部分负荷一级，表2满负荷二级，取一级", "1级",
     dict(category="舒适型/水冷式", cooling_capacity_kw=300, labelled_metric="6.00",
          labelled_secondary_metric="5.10")),
    ("heat_pump_chiller", "表1部分负荷三级，表2满负荷一级，取一级", "1级",
     dict(category="舒适型/水冷式", cooling_capacity_kw=300, labelled_metric="5.20",
          labelled_secondary_metric="5.30")),
    ("heat_pump_chiller", "满负荷达到一级，IPLV低于附加三级底线", "未达3级",
     dict(category="舒适型/水冷式", cooling_capacity_kw=300, labelled_metric="5.19",
          labelled_secondary_metric="5.30")),
    ("heat_pump_chiller", "数据中心风冷主指标达一级，COPc低于3.00", "未达3级",
     dict(category="数据中心专用型/风冷式", labelled_metric="6.80",
          labelled_secondary_metric="2.99")),
    ("heat_pump_chiller", "地板采暖主指标一级，两个附加值均恰达三级底线", "1级",
     dict(category="低环境温度空气源 / 地板采暖型", heating_capacity_kw=35,
          labelled_metric="3.60", labelled_secondary_metric="2.00",
          labelled_tertiary_metric="2.30")),
    ("heat_pump_chiller", "明确超出表6名义工况", "不在范围",
     dict(category="水源高温热泵 / H1a", design_condition="超出规定名义工况范围", labelled_metric=9)),
    ("heat_pump_chiller", "无H码且资料未明确工况", "无法判定",
     dict(category="循环供水式热泵高温热水机组", labelled_metric=9)),
    ("furnace_idle_loss", "空炉损耗按报告20%和60 kW查表12", "一等",
     dict(furnace="箱式炉", special_furnace="否", rated_temperature=950, rated_power=60, idle_loss_ratio_percent=20)),
    ("furnace_comparable_electric", "表8传送式连续炉报告可比单耗刚越过二等", "三等",
     dict(furnace="传送式连续炉", reported_consumption="390.0001")),
    ("furnace_comparable_fuel", "表8辊底炉恰为60 kgce/t，两个区间均不含等号", "无法判定",
     dict(furnace="辊底炉", reported_consumption=60)),
    ("furnace_product_energy", "第7.2条电加热真空热处理炉，实际单位产品能耗与同口径基准相等", "符合",
     dict(furnace="真空热处理炉", heating="电加热", actual=10, benchmark=10)),
    ("furnace_surface_rise", "表10间歇式电阻炉950℃，炉壳温升40℃、炉门或炉盖温升65℃",
     "炉壳温升：一等；炉门或炉盖温升：三等",
     dict(furnace="间歇式电阻炉", rated_temperature=950, shell_rise=40, door_rise=65)),
    ("furnace_heatup_time", "表11底装料立式多用炉空炉实测升温2 h，恰达限值", "符合",
     dict(furnace="底装料立式多用炉", large_volume="否", heatup_time=2)),
    ("furnace_equivalent_mass", "电热浴炉按式（A.10）将10 t合格工件折合为12 t", "已计算折合重量",
     dict(furnace="电热浴炉", qualified_mass=10, piece_weight="0.3", heated_piece_mass_kg="0.15",
          workshop="工具、模具专业生产厂或热处理专业厂")),
    ("furnace_appendix_energy", "箱式多用炉按式（A.3）折算100 kW·h电耗和2 kg燃料，合计129 kW·h",
     "已计算附录总耗能量",
     dict(electricity=100, unmetered_atmosphere="是", fuel_mode="按质量计量", fuel_heat=36000, fuel_quantity=2)),
    ("submersible_small", "小型泵型号查表并按电机保证值计算三级扣减", "未达3级",
     dict(pump_variant="QX和Q", rated_power="0.55", pump_model="QX15-7-0.55", thrust_disc_sliding_bearing="否",
          rated_motor_efficiency="75.5", pump_unit_efficiency=44)),
    ("submersible_small", "小型多级泵附录A原例，效率达到一级限值，缺少保证点符合性依据", "无法判定",
     dict(pump_variant="QS", pump_model="QS25-24/2-3", rated_power=3, pump_unit_efficiency="48.4993",
          small_pump_motor_basis="三相异步／充水式／2极", small_pump_impeller_suction="单吸",
          thrust_disc_sliding_bearing="否")),
    ("submersible_mixed", "蜗壳式混流泵按完整型号取保证效率，缺少保证点符合性依据", "资料不足",
     dict(pump_variant="蜗壳式", rated_power=45, pump_model="350QHW1100-10-45",
          pump_unit_efficiency=72)),
    ("submersible_mixed", "导叶式混流泵按零度叶片及规定点查表，缺少保证点符合性依据", "资料不足",
     dict(pump_variant="导叶式", rated_power=22, specified_flow=900, specified_head=5, mixed_blade_angle=0,
          pump_unit_efficiency="64.5")),
    ("submersible_large", "大中型三级57.30%的等号", "3级",
     dict(pump_variant="离心式", rated_power=50, specified_unit_efficiency=60, specified_head=10,
          head_at_rated_flow=10, pump_unit_efficiency="57.30")),
    ("submersible_well", "井用同型号、同功率，额定转速2900 r/min，缺少保证点符合性依据", "资料不足",
     dict(pump_variant="充水式", rated_power=140, rated_motor_efficiency=90, pump_unit_efficiency="70.5",
          pump_model="400QJ400-80", pump_rated_speed=2900)),
    ("submersible_well", "井用同型号、同功率，额定转速1450 r/min，缺少保证点符合性依据", "资料不足",
     dict(pump_variant="充水式", rated_power=140, rated_motor_efficiency=90, pump_unit_efficiency="70.5",
          pump_model="400QJ400-80", pump_rated_speed=1450)),
    ("blower_mechanical", "透平鼓风机流量低于表首", "不在范围",
     dict(medium_use="一般用途空气", inlet_flow="499.99", discharge_pressure=30, polytropic_efficiency="82.10")),
)


def _write_samples(blank, source, samples):
    """Fill worksheet values without reserializing the validated template styles."""
    with OOXMLWorkbook(blank) as book, ZipFile(source, "w") as output:
        by_part = {book._sheets[sheet]: data for sheet, data in samples.items()}
        output.comment = book.archive.comment
        for member in book.archive.infolist():
            payload = book.archive.read(member)
            if member.filename in by_part:
                root = _parse_xml(payload)
                data = root.find(_tag("sheetData"))
                existing = {int(row.get("r")): row for row in data}
                for number, values in by_part[member.filename].items():
                    row = existing.get(number)
                    if row is None:
                        row = ET.SubElement(data, _tag("row"), r=str(number))
                    cells = {cell.get("r"): cell for cell in row}
                    for column, value in values.items():
                        if value is None:
                            continue
                        reference = f"{column}{number}"
                        cell = cells.get(reference)
                        if cell is None:
                            cell = ET.SubElement(row, _tag("c"), r=reference)
                        if isinstance(value, str):
                            _set_inline(cell, value)
                        else:
                            cell[:] = []
                            cell.set("t", "n")
                            ET.SubElement(cell, _tag("v")).text = str(value)
                    row[:] = sorted(row, key=lambda cell: column_number(split_reference(cell.get("r"))[0]))
                data[:] = sorted(data, key=lambda row: int(row.get("r")))
                payload = _xml_bytes(root)
            output.writestr(member, payload)


def build(directory):
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "全设备标准复验输入.xlsx"
    keyfile = directory / "逐行预期.csv"
    if source.exists() or keyfile.exists():
        raise FileExistsError("请指定新的输出目录，保留已有复验文件。")
    with TemporaryDirectory() as temp:
        paths = AppDataPaths(Path(temp))
        extended = create_extended_analysis_service(with_persistence=False)
        batch = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=extended)
        template = batch.template_resource
        blank = template.download_to(Path(temp) / "blank.xlsx")
        key = []
        counts = Counter()
        inputs_by_sheet = {}

        def insert(name, code, reason, column, expected, values):
            counts[name] += 1
            row = counts[name] + 3
            inputs_by_sheet.setdefault(name, {})[row] = values
            key.append((code, name, row, f"{column}{row}", reason, expected))

        mapping = {}
        for code, (sheet, _, col, grade, values) in zip(STANDARDS, BASE_ROWS, strict=True):
            insert(sheet, code, "源表等级代表值", col, grade, values | {"D": 1})
            mapping[sheet] = code
        for sheet, _, col, grade, values in LegacyFourStandardBoundaryWorkbook.cases():
            insert(sheet, mapping[sheet], "容量、热值、压力或规定点边界", col, grade, values)
        extra = []
        for _, profile, data, expected in CASES:
            reason = extended.profiles[profile]["label"] + "源表样例"
            if profile == "centrifugal_fan":
                data = BASIC_CENTRIFUGAL_FAN
            if profile == "submersible_small":
                reason += "，缺少保证点符合性依据"
                expected = "无法判定"
            extra.append((profile, reason, expected, data))
        for profile, inputs, _, _, _ in application_cases():
            if profile == "submersible_large":
                # JB/T 11916 表1 P30/n1500为92.3%，表A.1 A/Q800为85%，表A.4 n_s120修正为0。
                inputs = inputs | {"specified_unit_efficiency": "77.455"}
                form = "按资料给定规定机组效率求一级限值"
            else:
                form = "按产品标准原表求一级限值"
            extra.append((profile, extended.profiles[profile]["label"] + form, "1级", inputs))
        samples = [*extra, *MORE]
        missing_profiles = set(extended.profiles) - {profile for profile, _, _, _ in samples}
        if missing_profiles:
            raise ValueError("人工复验缺少设备细类：" + "、".join(sorted(missing_profiles)))
        for profile, reason, expected, data in samples:
            spec = extended.profiles[profile]
            sheet = next(s for s in template.entry["sheets"] if profile in s.get("profiles", []))
            sheet = current_download_contract(sheet)
            fields = {(k, label, unit) for k, label, unit, _ in spec["fields"]}
            values = {}
            for field in sheet["fields"]:
                if is_retained_field(sheet, field):
                    continue
                fid, letter = field["field_id"], field["column"]
                if fid == "category_id":
                    values[letter] = spec["label"]
                elif fid == "quantity":
                    values[letter] = 1
                elif fid == "conclusion":
                    col = letter
                elif fid == "device_name":
                    values[letter] = reason
                elif ((fid, field["label"], field["unit"]) in fields and fid in data
                      and fid not in spec.get("legacy_workbook_fields", ())):
                    values[letter] = data[fid]
            insert(sheet["sheet_name"], spec["standard"].replace("-", "—"), reason, col, expected, values)
        _write_samples(blank, source, inputs_by_sheet)
        with keyfile.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("标准", "工作表", "输入行", "结果单元格", "用例", "独立预期"))
            writer.writerows(key)
        before = sha256(source.read_bytes()).digest()
        run = batch.evaluate_workbook(source)
        if run.batch_record_error or before != sha256(source.read_bytes()).digest():
            raise RuntimeError("批次保存或原文件保护未通过")
        observed = {sheet["sheet_name"]: sheet["data_row_count"] for sheet in run.summary.sheets}
        if observed != dict(counts):
            raise ValueError(f"各设备表的复验行数与应用读取不符：预期{dict(counts)}，实际{observed}")
        if run.summary.input_error_rows or run.summary.execution_error_rows:
            raise ValueError("人工复验的业务样例出现输入错误或执行失败")
        with closing(load_workbook(run.result_workbook, read_only=True, data_only=True)) as result:
            for standard, sheet, _, cell, reason, expected in key:
                actual = result[sheet][cell].value
                if actual != expected:
                    raise ValueError((standard, sheet, cell, reason, expected, actual))
        print(f"{len(set(k[0] for k in key))}项标准，{len(key)}行逐格通过。结果工作簿：{run.result_workbook}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    build(parser.parse_args().directory)
