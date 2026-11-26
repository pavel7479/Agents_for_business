
import json

from agents import function_tool

from src.services.knowledge_base import KnowledgeBase


class KnowledgeTools:
    """Инструменты агента для работы с базой знаний."""

    def __init__(self, knowledge_base: KnowledgeBase):

        self._knowledge_base = knowledge_base

    @staticmethod
    def _to_json(data) -> str:

        return json.dumps(
            data,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def get_tools(self) -> list:

        @function_tool
        async def find_materials(
            query: str = "",
        ) -> str:
            """
            Найти документы и транскрипции совещаний
            по названию или ключевому слову.
            Пустой запрос возвращает список материалов.
            """

            print("[TOOL] find_materials")

            if query.strip():

                results = self._knowledge_base.search(
                    query=query,
                    limit=3,
                )

                for item in results:

                    item["fragment"] = (
                        item["fragment"][:300]
                    )

            else:

                materials = (
                    self._knowledge_base.list_materials()
                )

                results = [
                    {
                        "id": item["id"],
                        "title": item["title"],
                        "kind": item["kind"],
                    }
                    for item in materials[:5]
                ]

                return self._to_json({
                    "count": len(materials),
                    "materials": results,
                    "has_more": len(materials) > 5,
                })

            return self._to_json({
                "count": len(results),
                "materials": results,
            })

        @function_tool
        async def read_material(
            material_id: str,
            offset: int = 0,
        ) -> str:
            """
            Прочитать документ или транскрипцию по ID.
            Для длинных материалов использовать
            next_offset для чтения следующего фрагмента.
            """

            print("[TOOL] read_material")

            material = (
                self._knowledge_base.get_material(
                    material_id
                )
            )

            if material is None:

                return self._to_json({
                    "success": False,
                    "error": "Материал не найден",
                })

            content = material["content"]

            offset = max(0, offset)

            end = min(
                offset + 900,
                len(content),
            )

            return self._to_json({
                "success": True,
                "id": material["id"],
                "title": material["title"],
                "kind": material["kind"],
                "content": content[offset:end],
                "total_length": len(content),
                "next_offset": (
                    end
                    if end < len(content)
                    else None
                ),
            })

        @function_tool
        async def create_document(
            title: str,
            content: str,
        ) -> str:
            """
            Создать и сохранить новый текстовый документ
            по явному запросу пользователя.
            """

            print("[TOOL] create_document")

            material = (
                self._knowledge_base.add_material(
                    title=title,
                    content=content,
                    kind="document",
                )
            )

            return self._to_json({
                "success": True,
                "id": material["id"],
                "title": material["title"],
                "message": "Документ создан",
            })

        return [
            find_materials,
            read_material,
            create_document,
        ]
