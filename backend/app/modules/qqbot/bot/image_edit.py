"""图生图 API 的后台配置与运行顺序。"""

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.common.enums import RET
from app.config.setting import settings
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.utils.crypto_util import CryptoUtil

from .model import QqBotImageEditConfigModel
from .schema import ImageEditConfigOutSchema, ImageEditConfigUpdateSchema, ImageEditProfileInputSchema, ImageEditProfileOutSchema

_ENVIRONMENT_PROFILE = "environment"
_CONFLICT = "图生图配置已更新，请重新加载后再保存"


def _current_config(record: QqBotImageEditConfigModel | None) -> tuple[int, dict]:
    if record is not None:
        return record.revision, record.config
    model = settings.QQBOT_IMAGE_EDIT_MODEL.strip()
    key = settings.QQBOT_IMAGE_EDIT_API_KEY.get_secret_value().strip()
    profiles = []
    if model and key:
        profiles.append(
            {
                "id": _ENVIRONMENT_PROFILE,
                "name": "原有图生图配置",
                "enabled": True,
                "provider": settings.QQBOT_IMAGE_EDIT_PROVIDER,
                "model": model,
                "base_url": settings.QQBOT_IMAGE_EDIT_BASE_URL.strip(),
                "request_timeout": settings.QQBOT_IMAGE_EDIT_TIMEOUT,
                "api_key": key,
            }
        )
    return 0, {"profiles": profiles, "active_profile_id": _ENVIRONMENT_PROFILE if profiles else "", "auto_failover": True}


async def _read_config() -> tuple[int, dict]:
    async with async_db_session() as session:
        return _current_config(await session.get(QqBotImageEditConfigModel, 1))


def _public_config(revision: int, config: dict) -> ImageEditConfigOutSchema:
    profiles = [ImageEditProfileOutSchema(**profile, configured=bool(profile.get("api_key"))) for profile in config["profiles"]]
    return ImageEditConfigOutSchema(**{**config, "profiles": profiles, "revision": revision})


async def get_image_edit_config() -> ImageEditConfigOutSchema:
    return _public_config(*await _read_config())


async def save_image_edit_config(data: ImageEditConfigUpdateSchema) -> ImageEditConfigOutSchema:
    ids = {profile.id for profile in data.profiles}
    if len(ids) != len(data.profiles):
        raise CustomException(msg="图生图配置 ID 不能重复", code=RET.BAD_REQUEST.code)

    enabled = [profile.id for profile in data.profiles if profile.enabled]
    active_id = data.active_profile_id or (enabled[0] if enabled else "")
    if active_id and active_id not in enabled:
        raise CustomException(msg="首选图生图 API 必须是已启用的配置", code=RET.BAD_REQUEST.code)

    try:
        async with async_db_session() as session, session.begin():
            record = await session.get(QqBotImageEditConfigModel, 1)
            revision, previous = _current_config(record)
            if revision != data.revision:
                raise CustomException(msg=_CONFLICT, code=RET.CONFLICT.code)
            old_keys = {(entry["id"], entry["provider"]): entry["api_key"] for entry in previous["profiles"]}
            profiles = []
            for profile in data.profiles:
                plain_key = profile.api_key.get_secret_value().strip()
                old_key = old_keys.get((profile.id, profile.provider), "")
                encrypted = CryptoUtil.encrypt(plain_key) if plain_key else (old_key if record else CryptoUtil.encrypt(old_key))
                if profile.enabled and not encrypted:
                    raise CustomException(msg=f"请填写「{profile.name}」的 API Key", code=RET.BAD_REQUEST.code)
                profiles.append({**profile.model_dump(exclude={"api_key"}), "api_key": encrypted})
            config = {"profiles": profiles, "active_profile_id": active_id, "auto_failover": data.auto_failover}
            if record is None:
                session.add(QqBotImageEditConfigModel(id=1, revision=1, config=config))
            else:
                result = await session.execute(
                    update(QqBotImageEditConfigModel).where(QqBotImageEditConfigModel.id == 1, QqBotImageEditConfigModel.revision == revision).values(revision=revision + 1, config=config)
                )
                if result.rowcount != 1:
                    raise CustomException(msg=_CONFLICT, code=RET.CONFLICT.code)
    except IntegrityError as exc:
        raise CustomException(msg=_CONFLICT, code=RET.CONFLICT.code) from exc
    return _public_config(revision + 1, config)


async def get_image_edit_candidates() -> list[ImageEditProfileInputSchema]:
    revision, config = await _read_config()
    enabled = [profile for profile in config["profiles"] if profile["enabled"]]
    active_id = config["active_profile_id"]
    enabled.sort(key=lambda profile: profile["id"] != active_id)
    if not config["auto_failover"]:
        enabled = enabled[:1]

    candidates = []
    for profile in enabled:
        try:
            key = CryptoUtil.decrypt(profile["api_key"]) if revision else profile["api_key"]
            candidates.append(ImageEditProfileInputSchema(**{**profile, "api_key": key}))
        except (RuntimeError, ValueError) as exc:
            logger.warning("无法读取图生图 API 配置: id={} error={}", profile["id"], type(exc).__name__)
    return candidates
