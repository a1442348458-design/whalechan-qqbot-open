from typing import Annotated, Literal

from fastapi import APIRouter, Query, Security

from app.common.response import SuccessResponse
from app.core.base_schema import AuthSchema
from app.core.dependencies import AuthPermission
from app.core.exceptions import CustomException
from app.core.router_class import OperationLogRoute

from .schema import SteamConfig, SteamPushKind, SteamPushRequest, SteamSchedule, SteamWatchCreate, SteamWatchKind, SteamWatchState
from .service import SteamService

SteamRouter = APIRouter(route_class=OperationLogRoute, prefix="/steam", tags=["QQ机器人-Steam"])
QueryAuth = Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:query"]))]
UpdateAuth = Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:update"]))]


@SteamRouter.get("/config", summary="Steam 配置（不返回密钥）")
async def config(auth: QueryAuth):
    return SuccessResponse(data=await SteamService.instance().config())


@SteamRouter.put("/config", summary="保存 Steam 提醒配置")
async def save_config(auth: UpdateAuth, data: SteamConfig):
    return SuccessResponse(data=await SteamService.instance().save_config(data), msg="配置已保存")


@SteamRouter.get("/schedule", summary="读取优惠推送时间与默认值")
async def schedule(auth: QueryAuth):
    config = await SteamService.instance().config()
    return SuccessResponse(data={
        "current": SteamSchedule.model_validate(config).model_dump(),
        "defaults": SteamSchedule().model_dump(),
    })


@SteamRouter.put("/schedule", summary="保存优惠推送时间")
async def save_schedule(auth: UpdateAuth, data: SteamSchedule):
    await SteamService.instance().save_schedule(data)
    return SuccessResponse(msg="推送时间已保存")


@SteamRouter.get("/search", summary="搜索 Steam 游戏")
async def search(auth: QueryAuth, keyword: Annotated[str, Query(min_length=1, max_length=120)]):
    return SuccessResponse(data=await SteamService.instance().search(keyword))


@SteamRouter.get("/quote/{appid}", summary="查询国区 Steam 价格")
async def quote(auth: QueryAuth, appid: int):
    return SuccessResponse(data=await SteamService.instance().quote(appid))


@SteamRouter.get("/giveaways", summary="查询 Steam 或 Epic 免费游戏活动")
async def giveaways(auth: QueryAuth, platform: Literal["steam", "epic"] = "steam"):
    service = SteamService.instance()
    if platform == "epic":
        return SuccessResponse(data=await service.epic_giveaways())
    return SuccessResponse(data=await service.localized_giveaways(await service.giveaways()))


@SteamRouter.get("/list", summary="查询 Steam 关注列表")
async def watches(auth: QueryAuth, keyword: str = "", kind: SteamWatchKind | Literal[""] = "", page_no: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    return SuccessResponse(data=await SteamService.instance().page(kind, keyword, page_no, page_size))


@SteamRouter.post("/watch", summary="创建或更新 Steam 关注")
async def create(auth: UpdateAuth, data: SteamWatchCreate):
    return SuccessResponse(data=await SteamService.instance().create_watch(data), msg="关注已保存，首次只建立基线")


@SteamRouter.put("/watch/{watch_id}", summary="启停 Steam 关注")
async def toggle(auth: UpdateAuth, watch_id: str, data: SteamWatchState):
    await SteamService.instance().change_watch(watch_id, enabled=data.enabled)
    return SuccessResponse(msg="关注状态已更新")


@SteamRouter.delete("/watch/{watch_id}", summary="删除 Steam 关注")
async def remove(auth: UpdateAuth, watch_id: str):
    await SteamService.instance().change_watch(watch_id)
    return SuccessResponse(msg="关注已删除")


@SteamRouter.get("/logs", summary="查询 Steam 提醒记录")
async def logs(auth: QueryAuth, keyword: str = "", page_no: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    return SuccessResponse(data=await SteamService.instance().page("", keyword, page_no, page_size, logs=True))


async def _current_groups():
    from app.modules.qqbot.core.service import QqBotService

    return await QqBotService.instance().get_group_list()


@SteamRouter.get("/group-subscriptions", summary="查询机器人各群的三类优惠订阅")
async def group_subscriptions(auth: QueryAuth):
    return SuccessResponse(data=await SteamService.instance().group_subscriptions(await _current_groups()))


async def _set_group_subscriptions(kinds: tuple[SteamPushKind, ...], enabled: bool):
    groups = await _current_groups()
    group_ids = {int(group["group_id"]) for group in groups}
    if not group_ids:
        raise CustomException(msg="机器人当前没有可管理的群")
    service = SteamService.instance()
    await service.set_group_subscriptions(group_ids, kinds, enabled)
    return SuccessResponse(data=await service.group_subscriptions(groups), msg="群订阅已批量更新")


@SteamRouter.put("/group-subscriptions", summary="批量启停所有群的三类优惠订阅")
async def set_all_group_subscriptions(auth: UpdateAuth, data: SteamWatchState):
    return await _set_group_subscriptions(("giveaway", "epic_giveaway", "group_lows"), data.enabled)


@SteamRouter.put("/group-subscriptions/{kind}", summary="批量启停所有群的指定类型优惠订阅")
async def set_group_subscriptions_by_kind(auth: UpdateAuth, kind: SteamPushKind, data: SteamWatchState):
    return await _set_group_subscriptions((kind,), data.enabled)


@SteamRouter.put("/group-subscriptions/{group_id}/{kind}", summary="启停群优惠订阅")
async def set_group_subscription(auth: UpdateAuth, group_id: int, kind: SteamPushKind, data: SteamWatchState):
    if not any(int(group["group_id"]) == group_id for group in await _current_groups()):
        raise CustomException(msg="该群不在机器人当前群列表中")
    await SteamService.instance().set_group_subscription(group_id, kind, data.enabled)
    return SuccessResponse(msg="群订阅已更新")


def _running_steam_plugin():
    from app.modules.qqbot.core.service import QqBotService

    core = QqBotService.instance()
    plugin = core.plugins.get("steam")
    if not core.started or plugin is None or not plugin.enabled:
        raise CustomException(msg="请先启动机器人并启用 Steam 插件")
    return plugin.instance


@SteamRouter.post("/check", summary="立即检查 Steam 提醒（可能发送消息）")
async def check(auth: UpdateAuth):
    return SuccessResponse(data=await _running_steam_plugin().check(), msg="检查完成")


@SteamRouter.post("/push-now", summary="向所选群立即推送指定类型的 Steam 活动")
async def push_now(auth: UpdateAuth, data: SteamPushRequest):
    result = await _running_steam_plugin().check(push_kinds=data.kinds, group_ids=data.group_ids)
    return SuccessResponse(data=result, msg="推送检查完成")
