
import asyncio

from pathlib import PurePosixPath
from typing import Literal

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)

from src.services.knowledge_base import KnowledgeBase
from src.services.document_loader import DocumentLoader
from src.services.audio_transcriber import AudioTranscriber


router = APIRouter(
    prefix="/api/materials",
    tags=["Materials"],
)


# ==========================================
# Получение списка материалов
# ==========================================

@router.get("")
async def list_materials(
    request: Request,
    kind: Literal["document", "meeting"] | None = None,
):

    knowledge_base: KnowledgeBase = (
        request.app.state.knowledge_base
    )

    materials = await asyncio.to_thread(
        knowledge_base.list_materials,
        kind,
    )

    return {
        "materials": materials,
        "count": len(materials),
    }


# ==========================================
# Загрузка документа или совещания
# ==========================================

@router.post("/upload", status_code=201)
async def upload_material(
    request: Request,
    file: UploadFile = File(...),
    kind: Literal["document", "meeting"] = Form(...),
    title: str = Form(default="", max_length=300),
):

    filename = PurePosixPath(
        (file.filename or "").replace("\\", "/")
    ).name

    extension = PurePosixPath(
        filename
    ).suffix.lower()

    is_audio = extension == ".wav"

    if is_audio and kind != "meeting":

        await file.close()

        raise HTTPException(
            status_code=400,
            detail=(
                "Аудиозаписи загружаются "
                "в разделе «Совещания»"
            ),
        )

    if (
        not is_audio
        and extension
        not in DocumentLoader.SUPPORTED_EXTENSIONS
    ):

        await file.close()

        raise HTTPException(
            status_code=400,
            detail="Неподдерживаемый формат файла",
        )

    max_size = (
        AudioTranscriber.MAX_FILE_SIZE
        if is_audio
        else DocumentLoader.MAX_FILE_SIZE
    )

    try:

        data = await file.read(max_size + 1)

    finally:

        await file.close()

    if not data:

        raise HTTPException(
            status_code=400,
            detail="Файл пустой",
        )

    if len(data) > max_size:

        raise HTTPException(
            status_code=413,
            detail="Превышен допустимый размер файла",
        )

    material_title = (
        title.strip()
        or PurePosixPath(filename).stem
    )

    # ======================================
    # Извлечение текста
    # ======================================

    try:

        if is_audio:

            settings = request.app.state.settings

            transcriber = AudioTranscriber(
                api_token=settings.mcp_api_token
            )

            content = await transcriber.transcribe(
                filename=filename,
                data=data,
            )

        else:

            loader = DocumentLoader()

            content = await asyncio.to_thread(
                loader.load,
                filename,
                data,
            )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from None

    except Exception as error:

        print(
            "[MATERIAL ERROR] "
            f"{type(error).__name__}"
        )

        raise HTTPException(
            status_code=502 if is_audio else 400,
            detail=(
                "Не удалось распознать аудиозапись"
                if is_audio
                else "Не удалось прочитать документ"
            ),
        ) from None

    # ======================================
    # Сохранение в единую базу знаний
    # ======================================

    knowledge_base: KnowledgeBase = (
        request.app.state.knowledge_base
    )

    material = await asyncio.to_thread(
        knowledge_base.add_material,
        title=material_title,
        content=content,
        kind=kind,
        filename=filename,
    )

    return {
        "success": True,
        "material": material,
        "message": (
            "Материал добавлен в базу знаний"
        ),
    }


# ==========================================
# Просмотр содержимого материала
# ==========================================

@router.get("/{material_id}")
async def get_material(
    request: Request,
    material_id: str,
):

    knowledge_base: KnowledgeBase = (
        request.app.state.knowledge_base
    )

    material = await asyncio.to_thread(
        knowledge_base.get_material,
        material_id,
    )

    if material is None:

        raise HTTPException(
            status_code=404,
            detail="Материал не найден",
        )

    return material
