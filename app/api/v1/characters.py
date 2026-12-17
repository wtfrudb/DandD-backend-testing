import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_async_session
from app.models.models import Character
from app.schemas.schemas import CharacterCreate, CharacterRead, CharacterUpdate

router = APIRouter(prefix="/characters", tags=["Characters"])


async def _ensure_unique_character_name(
    session: AsyncSession,
    name: str,
    exclude_id: uuid.UUID | None = None,
) -> None:
    """Запрещает одинаковые имена без учёта регистра и крайних пробелов.

    Это проверка в API без изменения существующей схемы SQLite.
    """
    result = await session.execute(select(Character.id, Character.name))
    requested_name = name.strip().casefold()
    for existing_id, existing_name in result.all():
        if existing_id == exclude_id:
            continue
        if existing_name.strip().casefold() == requested_name:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Персонаж с таким именем уже существует",
            )

@router.post("/", response_model=CharacterRead, status_code=status.HTTP_201_CREATED, description="Создание игрока")
async def create_character(
    char_data: CharacterCreate,
    session: AsyncSession = Depends(get_async_session)
):
    """
    Создание нового игрока
    """
    await _ensure_unique_character_name(session, char_data.name)
    character = Character(**char_data.model_dump())
    session.add(character)
    await session.commit()
    await session.refresh(character)
    return character

@router.get("/", response_model=List[CharacterRead], description="Получение списка игроков")
async def list_characters(session: AsyncSession = Depends(get_async_session)):
    """
    Получение списка всех игроков
    """
    result = await session.execute(select(Character).order_by(Character.name))
    return result.scalars().all()

@router.get("/{character_id}", response_model=CharacterRead, description="Получение игрока")
async def get_character(
    character_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session)
):
    """
    Получение конкретного игрока по его идентификатору
    """
    character = await session.get(Character, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="Персонаж не найден")
    return character

@router.patch("/{character_id}", response_model=CharacterRead, description="Обновление информации")
async def update_character(
    character_id: uuid.UUID,
    char_data: CharacterUpdate,
    session: AsyncSession = Depends(get_async_session)
):
    """
    Обновление информации об игроке
    """
    character = await session.get(Character, character_id)
    if not character:
        raise HTTPException(
            status_code=404,
            detail="Персонаж не найден"
        )
    update_data = char_data.model_dump(
        exclude_unset=True,
        exclude_none=True
    )
    # Явно переданный null очищает описание. Для остальных полей
    # сохраняем прежнюю обработку null как отсутствующего значения.
    if "description" in char_data.model_fields_set:
        update_data["description"] = char_data.description
    if not update_data:
        raise HTTPException(
            status_code=400,
            detail="Не указаны данные для обновления"
        )
    if "name" in update_data:
        await _ensure_unique_character_name(
            session, update_data["name"], exclude_id=character.id
        )
    for field, value in update_data.items():
        setattr(character, field, value)
    await session.commit()
    await session.refresh(character)
    return character

@router.delete("/{character_id}", status_code=status.HTTP_204_NO_CONTENT, description="Удаление персонажа")
async def delete_character(
    character_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session)
):
    """
    Удаление персонажа
    """
    character = await session.get(Character, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="Персонаж не найден")
    await session.delete(character)
    await session.commit()