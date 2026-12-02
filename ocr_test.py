"""Вывести сырой текст OCR для подбора регулярных выражений."""

import argparse
import sys
from contextlib import redirect_stdout
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "files", nargs="+", type=Path, help="Пути к изображениям или PDF"
    )
    parser.add_argument("--cpu", action="store_true", help="Запустить OCR на CPU")
    args = parser.parse_args()

    with redirect_stdout(sys.stderr):
        from ocr_services.convert import convert_img
        from ocr_services.ocr_model import OCRConfig, load_ocr
        from ocr_services.utils import del_temp_files

        model = load_ocr(OCRConfig(use_gpu=not args.cpu))

    failed = False
    for file in args.files:
        image_path = None
        try:
            image_path = convert_img(file.read_bytes(), file.name)
            with redirect_stdout(sys.stderr):
                result = next(iter(model.predict(image_path)), None)
            lines = (
                result.get("res", {}).get("rec_texts") or result.get("rec_texts", [])
                if result is not None
                else []
            )
            text = "\n".join(lines)
            if not text.strip():
                raise ValueError("Текст не распознан")

            if len(args.files) > 1:
                print(f"\n--- {file} ---")
            print(text)
        except Exception as error:
            print(f"{file}: {error}", file=sys.stderr)
            failed = True
        finally:
            del_temp_files(image_path)

    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
