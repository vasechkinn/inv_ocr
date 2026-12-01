import tempfile
import os
from pdf2image import convert_from_bytes
from PIL import Image
import pypdfium2 as pdfium


def save_byte_files(file: bytes, suffix: str = ".png") -> str:
    """
    сохранение бинарных файлов(картинок) во временный файл
    file: файл для загрузки и сохранения
    suffix: расширение
    return: путь к файлу
    """
    if not file:
        raise ValueError("Нет данных для записи")
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp:
        temp.write(file)
        return temp.name


def save_pil_file(img: Image.Image, suffix: str = ".png") -> str:
    """
    схранение изображения во временный файл
    img: преобразованное изображение
    suffix: расширение
    return: путь к файлу
    """
    if not img:
        raise ValueError("Нет данных для записи")
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp:
        img.save(temp.name)
        return temp.name


def del_temp_files(path: str):
    """
    удаление временных файлов
    path: путь к изображению
    """
    if path and os.path.exists(path):
        os.unlink(path)


def get_pdf_page_count(pdf_file: bytes) -> int:
    """
    получение количества страниц PDF без рендеринга изображений.

    pdf_file: байты PDF файла
    return: количество страниц
    """
    doc = pdfium.PdfDocument(pdf_file)
    page_count = len(doc)
    doc.close()
    return page_count


def render_first_pdf_page(pdf_file: bytes, dpi: int = 200) -> Image.Image | None:
    pages = convert_from_bytes(pdf_file, dpi=dpi, first_page=1, last_page=1)
    return pages[0] if pages else None
