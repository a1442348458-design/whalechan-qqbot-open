from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

SteamPushKind = Literal["giveaway", "epic_giveaway", "group_lows"]
SteamWatchKind = Literal["price", "giveaway", "epic_giveaway"]


class SteamPushRequest(BaseModel):
    group_ids: set[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=500)
    kinds: set[SteamPushKind] = Field(min_length=1)


class SteamSchedule(BaseModel):
    interval_minutes: int = Field(default=30, ge=10, le=1440)
    quiet_start: int = Field(default=23, ge=0, le=23)
    quiet_end: int = Field(default=8, ge=0, le=23)


class SteamConfig(SteamSchedule):
    enabled: bool = True
    api_key: str | None = Field(default=None, max_length=512)


class SteamWatchCreate(BaseModel):
    kind: SteamWatchKind = "price"
    appid: int = Field(default=0, ge=0, le=2147483647)
    owner_id: int = Field(gt=0)
    group_id: int | None = Field(default=None, gt=0)
    target_price: float | None = Field(default=None, ge=0, le=100000, allow_inf_nan=False)
    notify_new_low: bool = True
    notify_equal_low: bool = False

    @model_validator(mode="after")
    def check_appid(self):
        if self.kind == "price" and not self.appid:
            raise ValueError("价格关注必须指定 Steam AppID")
        if self.kind != "price":
            self.appid = 0
        return self


class SteamWatchState(BaseModel):
    enabled: bool
