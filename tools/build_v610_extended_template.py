"""生成可自动比较冷水机适用通道的统一输入模板。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_v69_extended_template import EXTENDED_ROUTE_GUIDES, build


if __name__ == "__main__":
    build("V6.10", route_guides=EXTENDED_ROUTE_GUIDES | {
        "热泵和冷水机组": "按机组型式填标称与实测指标。舒适型水冷主指标填IPLV、风冷填CSPF，附加指标1填COPc。表1其余机组附加1填表列COPc；表3按原表填COPdh、COPh；表7标准机型及大温差型填主AEER、附加1 EER，复合式只填主EER；表8填COPI。软件自动比较适用通道。表6按资料确认名义工况。",
        "多联式空调": "风冷单冷机名义制冷量不超过14000 W时填SEER及EERmin，取两项中较低等级；大于14000 W时仅填SEER。其他机组按相应类型填写。",
    })
