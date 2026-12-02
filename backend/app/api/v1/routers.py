"""v1 路由总表"""

from fastapi import APIRouter

from app.modules.ai.chat.controller import ChatRouter
from app.modules.common.file.controller import FileRouter
from app.modules.generator.gencode.controller import GenRouter
from app.modules.message.qq_official.controller import OfficialQQRouter
from app.modules.message.websocket.controller import MessageWsRouter
from app.modules.monitor.cache.controller import CacheRouter
from app.modules.monitor.error_log.controller import ErrorLogRouter
from app.modules.monitor.health.controller import HealthRouter
from app.modules.monitor.online.controller import OnlineRouter
from app.modules.monitor.server.controller import ServerRouter
from app.modules.qqbot.access.controller import AccessRouter
from app.modules.qqbot.bot.controller import BotRouter
from app.modules.qqbot.broadcast.controller import BroadcastRouter
from app.modules.qqbot.emoji.controller import EmojiRouter
from app.modules.qqbot.meme_archive.controller import MemeArchiveRouter
from app.modules.qqbot.petpet.controller import PetpetRouter
from app.modules.qqbot.plugin.controller import PluginRouter
from app.modules.qqbot.steam.controller import SteamRouter
from app.modules.qqbot.subscription.controller import SubscriptionRouter
from app.modules.qqbot.trpg.controller import TrpgRouter
from app.modules.system.auth.controller import AuthRouter
from app.modules.system.dept.controller import DeptRouter
from app.modules.system.dict.controller import DictRouter
from app.modules.system.log.controller import LogRouter
from app.modules.system.menu.controller import MenuRouter
from app.modules.system.notice.controller import NoticeRouter
from app.modules.system.params.controller import ParamsRouter
from app.modules.system.position.controller import PositionRouter
from app.modules.system.role.controller import RoleRouter
from app.modules.system.ticket.controller import TicketRouter
from app.modules.system.user.controller import UserRouter
from app.modules.system.versions.controller import VersionRouter
from app.modules.task.cronjob.job.controller import CronJobRouter
from app.modules.task.cronjob.node.controller import CronJobNodeRouter
from app.modules.task.storage.browse.controller import StorageBrowseRouter
from app.modules.task.storage.node.controller import StorageNodeRouter
from app.modules.task.storage.transfer.controller import StorageTransferRouter
from app.modules.task.storage.workflow.controller import StorageWorkflowRouter

# 域前缀 → 该域 controller 清单（唯一路由事实来源）
DOMAIN_CONTROLLERS: dict[str, list[APIRouter]] = {
    "/system": [
        AuthRouter,
        UserRouter,
        RoleRouter,
        MenuRouter,
        DeptRouter,
        PositionRouter,
        DictRouter,
        ParamsRouter,
        NoticeRouter,
        TicketRouter,
        VersionRouter,
        LogRouter,
    ],
    "/monitor": [
        CacheRouter,
        ErrorLogRouter,
        HealthRouter,
        OnlineRouter,
        ServerRouter,
    ],
    "/task": [
        CronJobRouter,
        CronJobNodeRouter,
        StorageBrowseRouter,
        StorageNodeRouter,
        StorageTransferRouter,
        StorageWorkflowRouter,
    ],
    "/ai": [ChatRouter],
    "/generator": [GenRouter],
    "/common": [FileRouter],
    "/message": [MessageWsRouter],
    "/qqbot": [
        BotRouter,
        OfficialQQRouter,
        BroadcastRouter,
        PluginRouter,
        SubscriptionRouter,
        AccessRouter,
        EmojiRouter,
        MemeArchiveRouter,
        PetpetRouter,
        SteamRouter,
        TrpgRouter,
    ],
}

api_v1 = APIRouter()
for prefix, controllers in DOMAIN_CONTROLLERS.items():
    router = APIRouter(prefix=prefix)
    for controller in controllers:
        router.include_router(controller)
    api_v1.include_router(router)
