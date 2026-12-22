"""离心泵工作簿回归夹具。每个用例独立使用临时工作簿和记录库。"""
from contextlib import closing
from datetime import date
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile, ZIP_DEFLATED

import openpyxl

from equipeffi.composition import create_batch_evaluation_service
from equipeffi.infrastructure.excel.pump_workbook_reader import PUMP_SHEET
from equipeffi.infrastructure.excel.template_resource import WorkbookTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.persistence.records_migrations import migrate_records_database


AS_OF = date(2026, 8, 23)
FIRST_DATA_ROW = 4


class PumpWorkbookTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = AppDataPaths(self.root / "app")
        migrate_records_database(self.paths.records_db, app_version="test")
        self.batch = create_batch_evaluation_service(paths=self.paths)

    @staticmethod
    def water(**overrides) -> dict:
        row = dict(B="水泵", C="M-001", D=1, E="1号车间", F="单级单吸清水离心泵",
                   G=100, H=50, I=2900, J=45, K="单吸", L=1, M=78)
        return row | overrides

    def make_input(self, name: str, rows: list[dict]) -> Path:
        path = self.root / name
        WorkbookTemplateResource().download_to(path)
        with closing(openpyxl.load_workbook(path)) as workbook:
            sheet = workbook[PUMP_SHEET]
            for number, values in enumerate(rows, FIRST_DATA_ROW):
                for column, value in values.items():
                    sheet[f"{column}{number}"] = value
            workbook.save(path)
        return path

    @staticmethod
    def pump_outcomes(result):
        return [entry["outcome"] for entry in result.outcomes
                if entry["sheet_name"] == PUMP_SHEET]

    def pump_outcome(self, result, index: int = 0):
        return self.pump_outcomes(result)[index]


def sheet_target(archive: ZipFile, sheet_name: str = PUMP_SHEET) -> str:
    """独立读取工作簿关系，避免用被测写入器定位预期工作表。"""
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    rels = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    for sheet in workbook.findall("{*}sheets/{*}sheet"):
        if sheet.get("name") == sheet_name:
            target = targets[sheet.attrib[rid]].lstrip("/")
            return target if target.startswith("xl/") else f"xl/{target}"
    raise AssertionError(f"找不到工作表 {sheet_name}")


def read_sheet_xml(path: Path) -> str:
    with ZipFile(path) as archive:
        return archive.read(sheet_target(archive)).decode("utf-8")


def rewrite_sheet_xml(path: Path, transform) -> Path:
    with ZipFile(path) as archive:
        target = sheet_target(archive)
        entries = {info: archive.read(info) for info in archive.infolist()}
        part = archive.getinfo(target)
        entries[part] = transform(entries[part].decode("utf-8")).encode("utf-8")
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for info, data in entries.items():
            archive.writestr(info, data)
    return path
