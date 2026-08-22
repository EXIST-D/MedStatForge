"""Regression checks for Chinese figures and monochrome Word reports."""

from __future__ import annotations

import sys
import os
import subprocess
from pathlib import Path

from docx import Document
from docx.shared import RGBColor


SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from build_report import add_text_paragraph, force_monochrome_document  # noqa: E402


def test_worker_builds_provision_cjk_fonts_and_r_resolver_prefers_them() -> None:
    repository_root = Path(os.getenv("MEDSTATFORGE_REPOSITORY_ROOT", SKILL_ROOT.parents[1]))
    full_worker = (repository_root / "services" / "worker" / "Dockerfile.r").read_text(encoding="utf-8")
    runtime_worker = (repository_root / "services" / "worker" / "Dockerfile.runtime").read_text(encoding="utf-8")
    figure_utils = (SKILL_ROOT / "modules" / "_shared" / "module_utils.R").read_text(encoding="utf-8")

    assert "fonts-noto-cjk" in full_worker
    assert "fonts-noto-cjk" in runtime_worker
    assert "Noto Sans CJK SC" in figure_utils
    assert "enc2utf8" in figure_utils


def test_word_report_forces_all_text_runs_to_black() -> None:
    document = Document()
    paragraph = add_text_paragraph(document, "中文结果段落")
    force_monochrome_document(document)

    assert paragraph.runs[0].font.color.rgb == RGBColor(0, 0, 0)


def test_worker_r_runtime_resolves_noto_cjk_and_renders_chinese_network_labels(tmp_path: Path) -> None:
    output = tmp_path / "中文网络图.png"
    utils_path = (SKILL_ROOT / "modules" / "_shared" / "module_utils.R").as_posix()
    output_path = output.as_posix()
    command = f'''
source("{utils_path}", encoding="UTF-8")
font <- resolve_medical_figure_font()
if (!identical(font, "Noto Sans CJK SC")) stop(paste("expected Noto CJK font, got", font))
grDevices::png("{output_path}", width=900, height=700, res=150, type="cairo", family=font)
apply_medical_base_figure_template(list(font_family=font))
matrix <- matrix(c(0, .35, .20, .35, 0, .25, .20, .25, 0), nrow=3)
dimnames(matrix) <- list(c("疲乏", "疼痛", "焦虑"), c("疲乏", "疼痛", "焦虑"))
qgraph::qgraph(matrix, labels=utf8_figure_label(rownames(matrix)), vsize=7, color="white", border.color="black", label.color="black", title=utf8_figure_label("中文网络图"))
grDevices::dev.off()
if (!file.exists("{output_path}") || file.info("{output_path}")$size < 1000) stop("network figure was not written")
'''
    result = subprocess.run(["Rscript", "-e", command], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    assert output.stat().st_size >= 1000
