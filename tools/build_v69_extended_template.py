"""生成含规定工况、保证点资料和报告直评字段的统一工作簿。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_v68_extended_template import ROUTE_GUIDES, build


EXTENDED_ROUTE_GUIDES = ROUTE_GUIDES | {
    "潜水电泵": "先选设备类型，填额定功率、被评机组效率。可填产品标准规定效率，或按型号、规定点及相应设备条件查表。井用填电机保证值，小型可查电机保证值；表内无点时可按附录A精确点补比转速及适用的叶轮、轴承条件。小型、井用、混流按适用等级填已有保证点验收结论。大中型、污水污物按规定流量填写扬程。",
    "热处理设备": "按实际评价项目填写。表8可直接填报告可比单耗，电炉用kW·h/t、燃料炉用kgce/t，也可用统计量计算。空炉损耗可使用报告直接给出的功率比（百分数），也可提供空炉损耗功率；两种路径均需额定功率选档。",
    "单元式空调": "普通型填写室内机静压和对应容量、指标。机房与恒温恒湿填AEER，通讯基站填COP，专用机组按资料选择类别。",
    "热泵和冷水机组": "按产品型式和用途选表，分别填写标准要求的标称与实测指标。表6按资料确认名义工况，有明确越界信息时选择超出范围。",
}


if __name__ == "__main__":
    build("V6.9", route_guides=EXTENDED_ROUTE_GUIDES)
