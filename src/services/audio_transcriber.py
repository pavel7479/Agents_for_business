
import wave

from io import BytesIO
from uuid import uuid4

import httpx


class AudioTranscriber:
    """Распознавание аудиозаписей совещаний."""

    API_URL = (
        "https://ai-api.neural-university.ru"
        "/v1/audio/transcriptions"
    )

    MODEL_NAME = "gpt-transcribe"

    MAX_FILE_SIZE = 50 * 1024 * 1024

    CHUNK_SECONDS = 60

    SUPPORTED_SAMPLE_RATES = {
        16000,
        24000,
        48000,
    }

    def __init__(self, api_token: str):

        if not api_token:
            raise ValueError(
                "API-токен не указан"
            )

        self._api_token = api_token

    def _split_audio(
        self,
        data: bytes,
    ) -> list[bytes]:
        """Разбиение WAV на аудиофрагменты."""

        if not data:
            raise ValueError("Аудиофайл пустой")

        if len(data) > self.MAX_FILE_SIZE:
            raise ValueError(
                "Размер аудиофайла превышает 50 МБ"
            )

        chunks = []

        try:

            with wave.open(
                BytesIO(data),
                "rb",
            ) as audio:

                channels = audio.getnchannels()

                sample_width = audio.getsampwidth()

                sample_rate = audio.getframerate()

                if channels != 1:
                    raise ValueError(
                        "Аудиозапись должна быть моно"
                    )

                if sample_width != 2:
                    raise ValueError(
                        "Требуется формат PCM16"
                    )

                if (
                    sample_rate
                    not in self.SUPPORTED_SAMPLE_RATES
                ):
                    raise ValueError(
                        "Допустимые частоты: "
                        "16, 24 или 48 кГц"
                    )

                if (
                    audio.getcomptype() != "NONE"
                ):
                    raise ValueError(
                        "Требуется WAV без сжатия"
                    )

                frames_per_chunk = (
                    sample_rate * self.CHUNK_SECONDS
                )

                minimum_frames = (
                    sample_rate // 10
                )

                while True:

                    frames = audio.readframes(
                        frames_per_chunk
                    )

                    if not frames:
                        break

                    frame_count = (
                        len(frames) // sample_width
                    )

                    # Дополняем слишком короткий
                    # фрагмент тишиной до 0,1 секунды.

                    if frame_count < minimum_frames:

                        missing_frames = (
                            minimum_frames - frame_count
                        )

                        frames += (
                            b"\x00" * missing_frames
                            * sample_width
                        )

                    buffer = BytesIO()

                    with wave.open(
                        buffer,
                        "wb",
                    ) as chunk:

                        chunk.setnchannels(channels)

                        chunk.setsampwidth(sample_width)

                        chunk.setframerate(sample_rate)

                        chunk.writeframes(frames)

                    chunks.append(
                        buffer.getvalue()
                    )

        except (wave.Error, EOFError):

            raise ValueError(
                "Некорректный WAV-файл"
            ) from None

        if not chunks:
            raise ValueError(
                "Аудиозапись не содержит данных"
            )

        return chunks

    async def transcribe(
        self,
        filename: str,
        data: bytes,
    ) -> str:
        """Преобразование аудиозаписи в текст."""

        if not filename.lower().endswith(".wav"):

            raise ValueError(
                "Поддерживаются аудиозаписи WAV"
            )

        chunks = self._split_audio(data)

        transcripts = []

        async with httpx.AsyncClient(
            timeout=120.0,
        ) as client:

            for index, chunk in enumerate(
                chunks,
                start=1,
            ):

                print(
                    f"[STT] Фрагмент "
                    f"{index}/{len(chunks)}"
                )

                response = await client.post(
                    self.API_URL,

                    headers={
                        "Authorization": (
                            f"Bearer {self._api_token}"
                        ),

                        "Idempotency-Key": str(uuid4()),
                    },

                    data={
                        "model": self.MODEL_NAME,

                        "response_format": "json",
                    },

                    files={
                        "file": (
                            f"chunk_{index}.wav",
                            chunk,
                            "audio/wav",
                        ),
                    },
                )

                if not response.is_success:

                    raise RuntimeError(
                        "Ошибка распознавания аудио. "
                        f"HTTP {response.status_code}. "
                        f"Фрагмент {index}."
                    )

                result = response.json()

                text = result.get("text", "")

                if not isinstance(text, str):

                    raise RuntimeError(
                        "Некорректный ответ STT API"
                    )

                text = text.strip()

                if text:
                    transcripts.append(text)

        transcript = "\n\n".join(
            transcripts
        )

        if not transcript:

            raise ValueError(
                "Не удалось распознать речь"
            )

        return transcript
