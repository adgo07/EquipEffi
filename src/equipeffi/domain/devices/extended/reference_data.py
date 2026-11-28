"""读取随软件交付的已核对表格，保留实际用于计算的资源哈希。"""
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json


# Hashes are of the release resource bytes; checkout line endings are pinned.
EXPECTED_SHA256 = {
    "air_water_candidate.json": "daa168648d5c5e45bd4474d0b4af0ab4a95291160605d79ac5f0aaa942ec3c04",
    "climate_candidate.json": "4aa9254f681a38ac1ef647bc627cc20561a08e0bca7e50acca00f8fc54b7cfb4",
    "gbt36561_2018_chapter7.json": "4e0580cee726a7ab4719bfe303233013dc074709e5b0e258fdfc85acd9562f56",
    "jbt10608_2017_guarantee_points.json": "c650359767c1eb9355f1390af2881ac909d15c36c53382d72b125e1aaba4f6fd",
    "gbt2816_2014_well_pump_points.json": "6c10aa700d6c27a9673a19be85d5abb92e3db5fe95df16b9a20aa2a1106b7d6c",
    "jbt11916_2025_centrifugal_basis.json": "681d2c06aa7a5593ba5bbb9c9200048c20ee0c0e2de4c3b6ecd15c068605ad37",
    "gbt24674_2021_sewage_pump_points.json": "8caf1ccebd830f811f6a0a7da263a914661346deb0d5d453f4993a62f77b5122",
    "gbt25409_2025_small_pump_points.json": "b5ef3fb4e1309cfbe6a7c77f6de60bfdc16603bffc0a996aa000f7b4e1adebf6",
    "gbt25409_2025_small_pump_annex_a.json": "3dfcfc7253412b4a5d062696924fb529441e5a785341234ce341f772d5b3520a",
}


def decode_standard_data(filename, data):
    digest = sha256(data).hexdigest()
    if digest != EXPECTED_SHA256[filename]:
        raise ValueError(f"标准表资源完整性检查失败：{filename}")
    return json.loads(data), digest


@lru_cache(maxsize=None)
def load_standard_data(filename):
    data = files("equipeffi").joinpath("resources", "standards", filename).read_bytes()
    return decode_standard_data(filename, data)


# Each section is checked separately so deployed standards sharing a file
# still have independent integrity checks. Hashes cover the exact JSON values
# and, for air/water, the original source identity for that section.
_AIR_WATER_SOURCES = {
    "fan": "gb19761_2020/data/table_values.json",
    "blower": "gb28381_2026/table_values.json",
    "submersible": "gb32030_2022/data/tables.json",
}
_SECTION_SHA256 = {
    "fan": "afab123872b12187f72c58964320cfd3f6ec6547a6f12d34955c7dc2505dfb62",
    "blower": "1a09a219065d40f490fa2544d3134649569ebc9bb3db164a907e844fc8c4520a",
    "submersible": "c0a522039d36d5e4aae0b9763b80238907feb228d54b6736d22cb99a2c5497b7",
    "unitary_ac": "b1ec8978bc59f7c10200b65dbf4a07202f312ec9dc4e8d4e2752fcef5c6e31b6",
    "duct_ac": "79078486dcf57a807817ec202fa5de0ee159ce8708cfde339a030b1de2eb1194",
    "multi_split_ac": "b443156375b032bd52bfd44779f6b34e9cb7501a0e187e9ce34c143514f3b094",
    "heat_pump_water_heater": "a396586adbcefc3224f7617da33667abb419f188a99e8c6871540882f01e2453",
    "heat_pump_chiller": "13a14a55a9da2d361b9bb9eae10883ec852870c8bb40af60bef263787efff059",
}


@lru_cache(maxsize=None)
def _shared_data(filename):
    data = files("equipeffi").joinpath("resources", "standards", filename).read_bytes()
    return json.loads(data), sha256(data).hexdigest()


@lru_cache(maxsize=None)
def load_standard_section(filename, section):
    data, digest = _shared_data(filename)
    if section not in data:
        raise ValueError(f"标准表资源缺少所选分区：{filename} / {section}")
    tables = data[section]
    source = _AIR_WATER_SOURCES.get(section)
    source_hashes = {source: data.get("source_sha256", {}).get(source)} if source else {}
    payload = [tables, source_hashes] if source else tables
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if sha256(encoded).hexdigest() != _SECTION_SHA256[section]:
        raise ValueError(f"标准表资源分区完整性检查失败：{filename} / {section}")
    return tables, digest, source_hashes


EXTENDED_CALCULATOR_VERSIONS = {
    "GB 19761-2020": "gb19761-2020.v2",
    "GB 28381-2026": "gb28381-2026.v1",
    "GB 32030-2022": "gb32030-2022.v4",
    "GB 19576-2019": "gb19576-2019.v2",
    "GB 37479-2019": "gb37479-2019.v1",
    "GB 21454-2021": "gb21454-2021.v2",
    "GB 29541-2013": "gb29541-2013.v1",
    "GB 19577-2024": "gb19577-2024.v3",
    "GB/T 36561-2018": "gbt36561-2018-chapter7.v2",
}


@lru_cache(maxsize=1)
def _fingerprints():
    data = files("equipeffi").joinpath("resources", "standards", "extended_rule_fingerprints.json").read_bytes()
    return json.loads(data)


def rule_identity(standard):
    digest = _fingerprints()[standard]["sha256"]
    revision = EXTENDED_CALCULATOR_VERSIONS[standard]
    return {"rule_version": revision, "calculator_version": f"{revision}+{digest[:12]}",
            "calculator_sha256": digest}
