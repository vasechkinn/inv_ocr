import json
from pathlib import Path

import pytest

from scripts.benchmark_extractors import FIELDS, ROOT, Fixture, main


def test_dataset_coverage_and_text_extraction() -> None:
    dataset = ROOT / "dataset"
    records: list[Fixture] = json.loads(
        (dataset / "ground_truth.json").read_text(encoding="utf-8")
    )
    files = {path for path in dataset.glob("*/*") if path.is_file()}
    assert len(records) == len(files) == 22
    assert {ROOT / row["path"] for row in records} == files
    types = {"fact": "tax_invoice", "inv": "invoice", "upd": "upd"}
    for row in records:
        assert row["document_type"] == types[Path(row["path"]).parent.name]
        assert set(row["expected"]) == set(FIELDS)
        assert any(value is not None for value in row["expected"].values())
    assert {row["document_type"] for row in records if row.get("ocr_text")} == set(
        types.values()
    )
    assert main(["--from-text"]) == 0


def test_mismatches_missing_values_and_skips(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records: list[Fixture] = [
        {
            "path": f"{number}.png",
            "document_type": "invoice",
            "ocr_text": text,
            "expected": {"summa": "100.01", "nds_percent": None},
        }
        for number, text in enumerate(
            ("Всего к оплате 100,01", "Итого: 100,02", "Без НДС", None)
        )
    ]
    ground_truth = tmp_path / "labels.json"
    ground_truth.write_text(json.dumps(records), encoding="utf-8")
    assert main(["--from-text", "--ground-truth", str(ground_truth)]) == 1
    output = capsys.readouterr()
    assert "skipped 1" in output.out
    row = next(line for line in output.out.splitlines() if line.startswith("summa"))
    assert row.split() == ["summa", "50.0%", "33.3%", "1/3"]
    assert "1.png summa" in output.err
    assert "2.png summa" in output.err
    assert "nds_percent" not in output.err
