import gzip
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.feather as feather
import pyarrow.ipc as ipc
import pyarrow.orc as orc
import pyreadr
import pyreadstat
from fastavro import writer as avro_writer
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.dataset_ingestion import SUPPORTED_DATASET_SUFFIXES
from app.main import app


class DatasetUploadFormatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def _project_id(self) -> str:
        return self.client.post("/api/projects", json={"name": "多格式数据上传"}).json()["id"]

    def test_xlsx_upload_is_profiled_and_normalized_for_the_worker(self) -> None:
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["id", "age", "outcome"])
        sheet.append([1, 42, 0])
        sheet.append([2, None, 1])
        binary = io.BytesIO()
        workbook.save(binary)

        response = self.client.post(
            f"/api/projects/{self._project_id()}/datasets/upload",
            files={"file": ("cohort.xlsx", binary.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["profile"]["rows"], 2)
        self.assertEqual(response.json()["profile"]["variables"][1]["missing_n"], 1)
        self.assertEqual(response.json()["source_format"], "xlsx")
        self.assertTrue(response.json()["storage_path"].endswith("analysis.csv"))

    def test_delimited_dat_is_detected_then_normalized_without_row_values_in_profile(self) -> None:
        response = self.client.post(
            f"/api/projects/{self._project_id()}/datasets/upload",
            files={"file": ("followup.dat", b"id;time;event\n1;3;0\n2;7;1\n", "text/plain")},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["source_format"], "dat")
        self.assertEqual(response.json()["profile"]["columns"], 3)
        self.assertNotIn("values", response.json()["profile"])

    def test_ambiguous_dat_is_rejected_instead_of_guessing_columns(self) -> None:
        response = self.client.post(
            f"/api/projects/{self._project_id()}/datasets/upload",
            files={"file": ("ambiguous.dat", b"only-one-column\n1\n2\n", "text/plain")},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("分隔符", str(response.json()["detail"]))

    def test_research_table_format_registry_covers_major_interchange_and_statistical_formats(self) -> None:
        expected = {
            # Delimited and spreadsheet exchange formats.
            ".tab", ".psv", ".xls", ".xlsm", ".xlsb", ".ods",
            # Columnar interchange formats.
            ".parquet", ".pq", ".feather", ".arrow", ".ipc", ".orc", ".avro",
            # Statistical packages used in clinical research.
            ".sav", ".zsav", ".por", ".dta", ".sas7bdat", ".s7bdat", ".xpt",
            # Common R and Weka data containers.
            ".rds", ".rda", ".rdata", ".arff", ".sqlite", ".sqlite3", ".db",
            ".ndjson", ".html", ".htm", ".xml",
        }

        self.assertTrue(expected.issubset(SUPPORTED_DATASET_SUFFIXES))

    def test_stata_and_parquet_uploads_are_profiled_then_normalized_to_internal_csv(self) -> None:
        frame = pd.DataFrame({"participant_id": [1, 2], "age": [43, 58], "event": [0, 1]})
        stata = io.BytesIO()
        frame.to_stata(stata, write_index=False)
        parquet = io.BytesIO()
        frame.to_parquet(parquet, index=False)

        for filename, content, expected_format in (
            ("followup.dta", stata.getvalue(), "dta"),
            ("followup.parquet", parquet.getvalue(), "parquet"),
        ):
            with self.subTest(filename=filename):
                response = self.client.post(
                    f"/api/projects/{self._project_id()}/datasets/upload",
                    files={"file": (filename, content, "application/octet-stream")},
                )

                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["source_format"], expected_format)
                self.assertEqual(response.json()["profile"]["rows"], 2)
                self.assertTrue(response.json()["storage_path"].endswith("analysis.csv"))

    def _temporary_bytes(self, suffix: str, write) -> bytes:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temporary:
            path = Path(temporary.name)
        try:
            write(path)
            return path.read_bytes()
        finally:
            path.unlink(missing_ok=True)

    def test_statistical_software_sources_are_read_then_normalized(self) -> None:
        frame = pd.DataFrame({"participant_id": [1, 2], "age": [43, 58], "event": [0, 1]})
        por_frame = frame.rename(columns={"participant_id": "pid"})
        cases = (
            ("cohort.sav", self._temporary_bytes(".sav", lambda path: pyreadstat.write_sav(frame, path)), "sav"),
            # SPSS portable files have an eight-character variable-name limit.
            ("cohort.por", self._temporary_bytes(".por", lambda path: pyreadstat.write_por(por_frame, path)), "por"),
            ("cohort.xpt", self._temporary_bytes(".xpt", lambda path: pyreadstat.write_xport(frame, path)), "xpt"),
            ("cohort.rds", self._temporary_bytes(".rds", lambda path: pyreadr.write_rds(str(path), frame)), "rds"),
        )

        for filename, content, expected_format in cases:
            with self.subTest(filename=filename):
                response = self.client.post(
                    f"/api/projects/{self._project_id()}/datasets/upload",
                    files={"file": (filename, content, "application/octet-stream")},
                )

                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["source_format"], expected_format)
                self.assertEqual(response.json()["profile"]["columns"], 3)

    def test_columnar_and_structured_sources_are_read_then_normalized(self) -> None:
        frame = pd.DataFrame({"participant_id": [1, 2], "age": [43, 58], "event": [0, 1]})
        table = pa.Table.from_pandas(frame, preserve_index=False)
        feather_buffer = io.BytesIO()
        feather.write_feather(table, feather_buffer)
        arrow_buffer = pa.BufferOutputStream()
        with ipc.new_file(arrow_buffer, table.schema) as arrow_file:
            arrow_file.write_table(table)
        orc_buffer = pa.BufferOutputStream()
        orc.write_table(table, orc_buffer)
        avro_buffer = io.BytesIO()
        avro_writer(avro_buffer, {
            "type": "record", "name": "Cohort", "fields": [
                {"name": "participant_id", "type": "long"}, {"name": "age", "type": "long"}, {"name": "event", "type": "long"},
            ],
        }, frame.to_dict(orient="records"))
        database = self._temporary_bytes(".sqlite", lambda path: self._write_sqlite(path, frame))
        cases = (
            ("cohort.feather", feather_buffer.getvalue(), "feather"),
            ("cohort.arrow", arrow_buffer.getvalue().to_pybytes(), "arrow"),
            ("cohort.orc", orc_buffer.getvalue().to_pybytes(), "orc"),
            ("cohort.avro", avro_buffer.getvalue(), "avro"),
            ("cohort.sqlite", database, "sqlite"),
            ("cohort.arff", b"@RELATION cohort\n@ATTRIBUTE participant_id NUMERIC\n@ATTRIBUTE age NUMERIC\n@ATTRIBUTE event {0,1}\n@DATA\n1,43,0\n2,58,1\n", "arff"),
            ("cohort.html", frame.to_html(index=False).encode(), "html"),
            ("cohort.xml", frame.to_xml(index=False).encode(), "xml"),
            ("cohort.csv.gz", gzip.compress(b"participant_id,age,event\n1,43,0\n2,58,1\n"), "csv.gz"),
        )

        for filename, content, expected_format in cases:
            with self.subTest(filename=filename):
                response = self.client.post(
                    f"/api/projects/{self._project_id()}/datasets/upload",
                    files={"file": (filename, content, "application/octet-stream")},
                )

                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["source_format"], expected_format)
                self.assertEqual(response.json()["profile"]["rows"], 2)

    @staticmethod
    def _write_sqlite(path: Path, frame: pd.DataFrame) -> None:
        with sqlite3.connect(path) as connection:
            frame.to_sql("cohort", connection, index=False)

    def test_multiple_table_source_requires_an_explicit_selection(self) -> None:
        workbook = io.BytesIO()
        with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
            pd.DataFrame({"id": [1], "age": [43]}).to_excel(writer, sheet_name="baseline", index=False)
            pd.DataFrame({"id": [1], "event": [1]}).to_excel(writer, sheet_name="follow_up", index=False)
        project_id = self._project_id()

        ambiguous = self.client.post(
            f"/api/projects/{project_id}/datasets/upload",
            files={"file": ("cohort.xlsx", workbook.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        selected = self.client.post(
            f"/api/projects/{project_id}/datasets/upload",
            data={"source_name": "follow_up"},
            files={"file": ("cohort.xlsx", workbook.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

        self.assertEqual(ambiguous.status_code, 422)
        self.assertIn("工作表/数据表名称", str(ambiguous.json()["detail"]))
        self.assertEqual(selected.status_code, 201)
        self.assertEqual(selected.json()["source_name"], "follow_up")

    def test_unsafe_serialized_python_data_is_not_accepted(self) -> None:
        response = self.client.post(
            f"/api/projects/{self._project_id()}/datasets/upload",
            files={"file": ("unsafe.pkl", b"not a safe data source", "application/octet-stream")},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("暂不支持", str(response.json()["detail"]))
