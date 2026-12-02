from typing import Annotated

from pydantic import BaseModel, Field


class PetpetMeaningSchema(BaseModel):
    template: str = Field(min_length=1, max_length=80)
    meaning: str = Field(min_length=1, max_length=300, description="表达的含义")
    usage: str = Field(default="", max_length=300, description="适用场景与对话例子")
    tags: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(default_factory=list, max_length=20)


class PetpetRenameSchema(BaseModel):
    template: str = Field(min_length=1, max_length=80)
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    aliases: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(default_factory=list, max_length=20)


class EditorFrame(BaseModel):
    image: str = Field(max_length=6_000_000)
    box: tuple[int, int, int, int] = (0, 0, 0, 0)
    boxes: list[tuple[int, int, int, int]] | None = Field(default=None, max_length=8)


class EditorSlot(BaseModel):
    role: str = Field(default="TO", pattern=r"^(FROM|TO)$")
    round: bool = False
    on_top: bool = True
    fit: str = Field(default="COVER", pattern=r"^(COVER|CONTAIN|FILL)$")
    angle: int = Field(default=0, ge=-180, le=180)


class PetpetEditorSchema(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    aliases: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(default_factory=list, max_length=20)
    frames: list[EditorFrame] = Field(min_length=1, max_length=120)
    delay: int = Field(default=65, ge=20, le=2000)
    round: bool = False
    on_top: bool = True
    fit: str = Field(default="COVER", pattern=r"^(COVER|CONTAIN|FILL)$")
    angle: int = Field(default=0, ge=-180, le=180)
    in_random: bool = False
    avatar: str | None = Field(default=None, max_length=8_000_000)
    from_avatar: str | None = Field(default=None, max_length=8_000_000)
    slots: list[EditorSlot] | None = Field(default=None, min_length=1, max_length=8)
