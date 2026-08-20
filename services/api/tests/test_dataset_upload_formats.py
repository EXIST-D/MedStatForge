import io
import unittest

from fastapi.testclient import TestClient
from openpyxl import Workbook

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
