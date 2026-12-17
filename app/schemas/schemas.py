import uuid
from datetime import datetime
from typing import Optional, List, Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.models import EncounterStatus, EventType

def normalize_character_name(value):
    """Убирает крайние пробелы до проверки длины и непустого значения."""
    return value.strip() if isinstance(value, str) else value


class CharacterBase(BaseModel):
    name: str = Field(..., max_length=100)
    type: str = "player"
    initiative_modifier: int = 0
    max_hp: int = Field(..., gt=0)
    description: Optional[str] = None


class CharacterCreate(CharacterBase):
    name: str = Field(..., min_length=1, max_length=100)
    # Только участник-игрок или NPC. Класс D&D (wizard, fighter и т. п.) — не тип.
    type: Literal["player", "npc"] = "player"

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value):
        return normalize_character_name(value)

class CharacterRead(CharacterBase):
    id: uuid.UUID
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class MonsterTemplateBase(BaseModel):
    name: str = Field(..., max_length=100)
    type: str = "npc"
    initiative_modifier: int = 0
    max_hp: int = Field(..., gt=0)
    description: Optional[str] = None

class MonsterTemplateCreate(MonsterTemplateBase):
    # Шаблоны бестиария всегда являются NPC.
    name: str = Field(..., min_length=1, max_length=100)
    type: Literal["npc"] = "npc"

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value):
        return normalize_character_name(value)

class MonsterTemplateRead(MonsterTemplateBase):
    id: uuid.UUID
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class CombatantCreate(BaseModel):
    character_id: Optional[uuid.UUID] = None
    monster_template_id: Optional[uuid.UUID] = None
    name: str
    is_npc: bool = True
    max_hp: int
    initiative_modifier: int = 0
    initiative_roll: Optional[int] = None  # Для игроков передается с фронта

class CombatantRead(BaseModel):
    id: uuid.UUID
    encounter_id: uuid.UUID
    character_id: Optional[uuid.UUID]
    monster_template_id: Optional[uuid.UUID]
    name: str
    is_npc: bool
    max_hp: int
    current_hp: int
    initiative_modifier: int
    initiative_roll: Optional[int]
    total_initiative: Optional[int]
    turn_order: Optional[int]
    tie_break_roll: Optional[int] = None
    tie_break_total: Optional[int] = None
    tie_break_resolved: bool = False
    is_defeated: bool
    model_config = ConfigDict(from_attributes=True)


class EncounterCreate(BaseModel):
    title: str = Field(..., max_length=150)

class EncounterRead(BaseModel):
    id: uuid.UUID
    title: str
    status: EncounterStatus
    current_round: int
    active_combatant_id: Optional[uuid.UUID]
    created_at: datetime
    finished_at: Optional[datetime]
    combatants: List[CombatantRead] = Field(default_factory=list)
    initiative_ties: List[List[CombatantRead]] = Field(default_factory=list)
    model_config = ConfigDict(from_attributes=True)

class CombatEventRead(BaseModel):
    id: uuid.UUID
    encounter_id: uuid.UUID
    round: int
    actor_id: Optional[uuid.UUID]
    target_id: Optional[uuid.UUID]
    event_type: EventType
    payload: dict
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class AddCharacterCombatantRequest(BaseModel):
    character_id: uuid.UUID
    initiative_roll: int = Field(..., ge=1, le=20)

class AddMonsterCombatantRequest(BaseModel):
    monster_template_id: uuid.UUID
    custom_name: Optional[str] = None

class CharacterUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    max_hp: int | None = Field(default=None, gt=0)
    initiative_modifier: int | None = None
    description: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value):
        return normalize_character_name(value)


class MonsterTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    max_hp: int | None = Field(default=None, gt=0)
    initiative_modifier: int | None = None
    description: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value):
        return normalize_character_name(value)

class ResolveTiesRequest(BaseModel):
    player_rolls: dict[
        uuid.UUID,
        Annotated[int, Field(ge=1, le=20)]
    ]