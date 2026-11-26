
from io import BytesIO
from pathlib import Path

import pymupdf

from docx import Document


class DocumentLoader:
    """Извлечение текста из документов."""

    SUPPORTED_EXTENSIONS = {
        ".txt",
        ".pdf",
        ".docx",
    }

    MAX_FILE_SIZE = 10 * 1024 * 1024

    def load(
        self,
        filename: str,
        data: bytes,
    ) -> str:
        """Извлечение текста из загруженного файла."""

        if not data:
            raise ValueError("Файл пустой")

        if len(data) > self.MAX_FILE_SIZE:
            raise ValueError(
                "Размер файла превышает 10 МБ"
            )

        extension = Path(filename).suffix.lower()

        if extension not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(
                "Поддерживаются только TXT, PDF и DOCX"
            )

        loaders = {
            ".txt": self._load_txt,
            ".pdf": self._load_pdf,
            ".docx": self._load_docx,
        }

        text = loaders[extension](data).strip()

        if not text:
            raise ValueError(
                "Не удалось извлечь текст из документа"
            )

        return text

    @staticmethod
    def _load_txt(data: bytes) -> str:
        """Чтение текстового файла."""

        for encoding in ("utf-8-sig", "cp1251"):

            try:
                return data.decode(encoding)

            except UnicodeDecodeError:
                continue

        raise ValueError(
            "Не удалось определить кодировку файла"
        )

    @staticmethod
    def _load_pdf(data: bytes) -> str:
        """Извлечение текста из PDF."""

        with pymupdf.open(
            stream=data,
            filetype="pdf",
        ) as document:

            if document.needs_pass:
                raise ValueError(
                    "PDF защищён паролем"
                )

            pages = []

            for page in document:

                text = page.get_text(
                    sort=True
                ).strip()

                if text:
                    pages.append(text)

            return "\n\n".join(pages)

    @staticmethod
    def _load_docx(data: bytes) -> str:
        """Извлечение текста из Word."""

        document = Document(
            BytesIO(data)
        )

        parts = []

        for paragraph in document.paragraphs:

            text = paragraph.text.strip()

            if text:
                parts.append(text)

        for table in document.tables:

            for row in table.rows:

                cells = [
                    cell.text.strip()
                    for cell in row.cells
                ]

                parts.append(
                    " | ".join(cells)
                )

        return "\n\n".join(parts)
