"""TRPG 跑团子模块数据访问层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_crud import CRUDBase
from app.core.base_schema import AuthSchema

from .model import (
    QqBotTrpgCharacterLibModel,
    QqBotTrpgCharacterModel,
    QqBotTrpgMessageModel,
    QqBotTrpgScenarioModel,
    QqBotTrpgSessionModel,
)
from .schema import ScenarioCreateSchema, ScenarioUpdateSchema


class ScenarioCRUD(CRUDBase[QqBotTrpgScenarioModel, ScenarioCreateSchema, ScenarioUpdateSchema]):
    """剧本数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotTrpgScenarioModel, auth=auth, db=db)


class SessionCRUD(CRUDBase[QqBotTrpgSessionModel, dict, None]):
    """会话数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotTrpgSessionModel, auth=auth, db=db)


class CharacterCRUD(CRUDBase[QqBotTrpgCharacterModel, dict, None]):
    """角色卡数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotTrpgCharacterModel, auth=auth, db=db)


class CharacterLibCRUD(CRUDBase[QqBotTrpgCharacterLibModel, dict, None]):
    """角色卡库数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotTrpgCharacterLibModel, auth=auth, db=db)


class MessageCRUD(CRUDBase[QqBotTrpgMessageModel, dict, None]):
    """对话历史数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotTrpgMessageModel, auth=auth, db=db)
