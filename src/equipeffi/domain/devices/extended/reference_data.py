"""读取随软件交付的已核对表格，保留实际用于计算的资源哈希。"""
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json

from .rule_versions import STANDARD_RULE_VERSIONS


# Hashes are of the release resource bytes; checkout line endings are pinned.
EXPECTED_SHA256 = {
    "gbt2818_2014_motor_guarantees.json": "3e9d5b6f1d3dea219a2c8567b1bfa62839b26422e0d7402c9d5fa9aff0e09985",
    "air_water_candidate.json": "daa168648d5c5e45bd4474d0b4af0ab4a95291160605d79ac5f0aaa942ec3c04",
    "climate_candidate.json": "4aa9254f681a38ac1ef647bc627cc20561a08e0bca7e50acca00f8fc54b7cfb4",
    "gbt36561_2018_chapter7.json": "4e0580cee726a7ab4719bfe303233013dc074709e5b0e258fdfc85acd9562f56",
    "jbt10608_2017_guarantee_points.json": "c650359767c1eb9355f1390af2881ac909d15c36c53382d72b125e1aaba4f6fd",
    "jbt10608_2017_motor_guarantees.json": "1b0959ca30de4793204e2b333f2a4f7f0afa4854982dd19150cacc07bf3dacb0",
    "jbt10608_2017_annex_curves.json": "d6f310813c037484a1aa02255b012c626a7c716dfc77021a5e846ae32c5ae53a",
    "gbt2816_2014_well_pump_points.json": "6c10aa700d6c27a9673a19be85d5abb92e3db5fe95df16b9a20aa2a1106b7d6c",
    "gbt2816_2014_annex_a_curves.json": "b11c01656b91043233937fa8c93e84595db5027637e7fd566bcf6a940affdeb1",
    "jbt11916_2025_axial_mixed_annex.json": "df2404f3d1109dbb63d98026479e61c5fef740eeb6765a0d2d5de6382ee333f7",
    "jbt11916_2025_annex_curves.json": "ac93a6b463577096d8358ecbbee8b55a79df7f3031f1352bad389aa91d28c267",
    "jbt11916_2025_centrifugal_basis.json": "681d2c06aa7a5593ba5bbb9c9200048c20ee0c0e2de4c3b6ecd15c068605ad37",
    "jbt11916_2025_motor_guarantees.json": "083d00d249a522e8956862e271ca4853d8ae253de0be1057cc64459d4d74efbb",
    "gbt24674_2021_sewage_pump_points.json": "fe74141b48dce0fcced1bc33001470a99d298b512e90a4dd79fe0fd34d21e872",
    "gbt25409_2025_small_pump_points.json": "b5ef3fb4e1309cfbe6a7c77f6de60bfdc16603bffc0a996aa000f7b4e1adebf6",
    "gbt25409_2025_small_pump_annex_a.json": "8c82f25442b4ef853546a8c0bfc85dd9db0b9d799f73a80c6c037e9cb245d141",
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


@lru_cache(maxsize=1)
def _fingerprints():
    data = files("equipeffi").joinpath("resources", "standards", "extended_rule_fingerprints.json").read_bytes()
    return json.loads(data)


def rule_identity(standard):
    digest = _fingerprints()[standard]["sha256"]
    revision = STANDARD_RULE_VERSIONS[standard]
    return {"rule_version": revision, "calculator_version": f"{revision}+{digest[:12]}",
            "calculator_sha256": digest}
