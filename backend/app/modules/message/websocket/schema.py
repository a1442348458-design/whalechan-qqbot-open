"""消息模块 Pydantic 模型。

两类模型：
1. 外部协议模型（OneBot 11 / NapCat 系实现）——接收事件的解析模型、发送消息段的构造模型、action 响应模型；
2. HTTP 管理接口模型——controller 层请求校验与响应序列化。
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.base_schema import BaseQueryParam, BaseSchema
from app.core.validator import DateTimeStr

# 对外协议中「机器人自己发送的消息」与「他人发送的消息」使用不同 post_type 上报
POST_TYPE_MESSAGE = "message"
POST_TYPE_MESSAGE_SENT = "message_sent"

# ================================================= #
# *************** 外部协议：接收事件 *************** #
# ================================================= #


class EventBaseSchema(BaseModel):
    """事件公共字段（宽松解析：未建模字段直接忽略，避免协议扩展导致解析失败）"""

    model_config = ConfigDict(extra="ignore")

    time: int = Field(default=0, description="事件时间戳（秒）")
    self_id: int = Field(default=0, description="机器人账号")
    post_type: str = Field(default="", description="上报类型")


class SenderSchema(BaseModel):
    """消息发送者"""

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(default=0, description="发送者账号")
    nickname: str = Field(default="", description="昵称")
    card: str = Field(default="", description="群名片")
    role: str = Field(default="", description="群内角色")


class MessageSegmentSchema(BaseModel):
    """消息段（接收）"""

    model_config = ConfigDict(extra="ignore")

    type: str = Field(default="", description="片段类型：text/image/face/reply/at 等")
    data: dict[str, Any] = Field(default_factory=dict, description="片段数据")


class HeartbeatStatusSchema(BaseModel):
    """心跳状态"""

    model_config = ConfigDict(extra="ignore")

    online: bool = Field(default=False, description="是否在线")
    good: bool = Field(default=False, description="状态是否正常")


class MetaEventSchema(EventBaseSchema):
    """元事件（meta_event）：lifecycle / heartbeat 等"""

    post_type: Literal["meta_event"] = "meta_event"
    meta_event_type: str = Field(default="", description="lifecycle / heartbeat")
    sub_type: str = Field(default="", description="connect / enable / disable 等")
    interval: int = Field(default=0, description="心跳间隔（毫秒）")
    status: HeartbeatStatusSchema | None = Field(default=None, description="心跳状态")


class MessageEventSchema(EventBaseSchema):
    """消息事件（post_type: message=他人发送 / message_sent=机器人自己发送）"""

    post_type: str = Field(default=POST_TYPE_MESSAGE, description="message / message_sent")
    message_type: Literal["group", "private"] = Field(default="private", description="消息类型")
    sub_type: str = Field(default="", description="子类型：normal/friend/group 等")
    message_id: int = Field(default=0, description="消息ID")
    real_id: int = Field(default=0, description="真实消息ID")
    user_id: int = Field(default=0, description="发送者账号")
    raw_message: str = Field(default="", description="原始文本")
    message: list[MessageSegmentSchema] = Field(default_factory=list, description="消息段数组")
    message_format: str = Field(default="array", description="消息格式：array/string")
    sender: SenderSchema = Field(default_factory=SenderSchema, description="发送者信息")
    group_id: int | None = Field(default=None, description="群ID（群聊）")
    group_name: str = Field(default="", description="群名称（群聊）")
    target_id: int | None = Field(default=None, description="目标账号（私聊）")


class NoticeEventSchema(EventBaseSchema):
    """通知事件（post_type=notice）。

    机器人被拉进群时 NapCat 上报 ``notice_type=group_increase``：
    ``sub_type=invite``（被成员邀请）/ ``approve``（管理员审批通过），
    ``user_id`` 是入群者（机器人自己入群时等于 ``self_id``），``operator_id`` 是邀请人。
    """

    post_type: Literal["notice"] = "notice"
    notice_type: str = Field(default="", description="group_increase / group_decrease / group_ban 等")
    sub_type: str = Field(default="", description="invite / approve / leave / kick / kick_me 等")
    group_id: int = Field(default=0, description="群ID")
    user_id: int = Field(default=0, description="事件主体账号（入群者/退群者等）")
    operator_id: int = Field(default=0, description="操作者账号（邀请人/管理员等）")
    target_id: int = Field(default=0, description="好友/私聊相关目标账号")
    message_id: int = Field(default=0, description="消息ID（撤回等事件）")
    duration: int = Field(default=0, description="禁言时长（秒）")
    file: dict[str, Any] | None = Field(default=None, description="文件信息（群文件上传）")


class RequestEventSchema(EventBaseSchema):
    """请求事件（post_type=request）。

    群邀请：``request_type=group`` + ``sub_type=invite``，``user_id`` 是邀请人，
    ``flag`` 用于调用 ``set_group_add_request`` 同意/拒绝。
    """

    post_type: Literal["request"] = "request"
    request_type: str = Field(default="", description="friend / group")
    sub_type: str = Field(default="", description="add / invite / friend")
    group_id: int = Field(default=0, description="群ID（群相关请求）")
    user_id: int = Field(default=0, description="申请者/邀请人账号")
    comment: str = Field(default="", description="验证信息 / 附言")
    flag: str = Field(default="", description="请求标识（处理请求时回传）")


class ActionResponseSchema(BaseModel):
    """action 调用响应"""

    model_config = ConfigDict(extra="allow")

    status: str = Field(default="", description="ok / failed")
    retcode: int = Field(default=0, description="返回码，0 表示成功")
    data: Any = Field(default=None, description="业务数据")
    message: str = Field(default="", description="错误信息")
    wording: str = Field(default="", description="错误提示")
    echo: str = Field(default="", description="回显标识（请求-响应匹配用）")

    @property
    def ok(self) -> bool:
        """是否调用成功"""
        return self.status == "ok" and self.retcode == 0

    @property
    def sent_message_id(self) -> int | None:
        """发送类接口返回的消息ID（data.message_id）"""
        if isinstance(self.data, dict) and self.data.get("message_id") is not None:
            return int(self.data["message_id"])
        return None

    @property
    def error_text(self) -> str:
        """失败时的可读错误信息"""
        return self.wording or self.message or f"retcode={self.retcode}"


# ================================================= #
# *************** 外部协议：发送消息段 ************* #
# ================================================= #


class OutTextDataSchema(BaseModel):
    """发送-文本段数据"""

    text: str = Field(..., description="文本内容")


class OutImageDataSchema(BaseModel):
    """发送-图片段数据

    注意：字段名是 OneBot 标准的 ``file``（实测服务端对 ``fille`` 等拼写返回 retcode=1200）。
    值支持 ``base64://<b64>`` / URL / 本地路径。
    """

    file: str = Field(..., description="图片引用：base64://<b64> / URL / 本地路径")


class OutReplyDataSchema(BaseModel):
    """发送-回复段数据"""

    id: str = Field(..., description="被回复的消息ID")


class OutNodeDataSchema(BaseModel):
    """发送-合并转发节点数据（伪造聊天记录的一段对话）。

    OneBot 11 / NapCat 的合并转发节点：``user_id`` + ``nickname`` 决定该条消息
    显示的发送者，``content`` 是该"发送者"说出的消息段数组（可含文本/图片等）。
    """

    user_id: str = Field("", description="伪造的发送者 QQ 号")
    nickname: str = Field("", description="伪造的发送者昵称")
    content: list[dict[str, Any]] = Field(default_factory=list, description="该节点的消息段数组")


# ================================================= #
# *************** HTTP 管理接口模型 *************** #
# ================================================= #


class SendTargetMixin(BaseModel):
    """发送目标：群聊与私聊二选一。

    服务端（实测）不支持「快速操作」（无目标的裸消息段数组直发），因此目标必须显式指定。
    """

    group_id: int | None = Field(default=None, description="群ID（群聊发送）")
    user_id: int | None = Field(default=None, description="用户ID（私聊发送）")

    @model_validator(mode="after")
    def validate_target(self):
        """校验目标：group_id 与 user_id 必须且只能提供一个"""
        if self.group_id and self.user_id:
            raise ValueError("group_id 与 user_id 只能二选一")
        if not self.group_id and not self.user_id:
            raise ValueError("必须指定 group_id（群聊）或 user_id（私聊）")
        return self


class WsSendTextSchema(SendTargetMixin):
    """发送文本消息"""

    text: str = Field(..., min_length=1, max_length=8000, description="文本内容")
    reply_to: int | None = Field(default=None, description="引用回复的消息ID（可选）")


class WsSendImageSchema(SendTargetMixin):
    """发送图片消息：file 与 base64_data 至少提供一个"""

    file: str | None = Field(default=None, description="图片引用：base64://<b64> / URL / 本地路径")
    base64_data: str | None = Field(default=None, description="图片 base64 数据（自动补 base64:// 前缀）")

    @model_validator(mode="after")
    def validate_file(self):
        """校验图片数据来源"""
        if not self.file and not self.base64_data:
            raise ValueError("file 与 base64_data 至少提供一个")
        return self


class WsSendReplySchema(SendTargetMixin):
    """回复消息：引用 message_id 并以文本回复"""

    message_id: int = Field(..., description="被回复的消息ID")
    text: str = Field(..., min_length=1, max_length=8000, description="回复文本")


class WsSendSegmentsSchema(SendTargetMixin):
    """发送自定义消息段数组（文本+图片混排等）。

    示例（图文混排发送在同一条消息里）：

    .. code-block:: json

        {
          "group_id": 123456,
          "segments": [
            {"type": "text", "data": {"text": "看这张图："}},
            {"type": "image", "data": {"file": "base64://<base64数据>"}}
          ]
        }
    """

    segments: list[dict[str, Any]] = Field(
        ...,
        min_length=1,
        description="消息段数组，可自由组合类型（text/image/reply/at 等）",
    )
    reply_to: int | None = Field(default=None, description="引用回复的消息ID（可选，自动插入到消息首位）")

    @model_validator(mode="after")
    def validate_segments(self):
        """校验每个消息段必须包含 type 字段"""
        for index, segment in enumerate(self.segments):
            if not isinstance(segment, dict) or not segment.get("type"):
                raise ValueError(f"第 {index + 1} 个消息段缺少 type 字段")
        return self


class WsStatusOutSchema(BaseModel):
    """消息接入状态"""

    transport: Literal["onebot", "qq_official"] = "onebot"
    enabled: bool = Field(default=False, description="配置是否启用")
    started: bool = Field(default=False, description="服务是否已启动")
    connected: bool = Field(default=False, description="链路是否已连接")
    state: str = Field(default="disconnected", description="连接状态，官方 QQ 等待回调时为 listening")
    url: str = Field(default="", description="服务端地址（令牌已脱敏）")
    self_id: int | None = Field(default=None, description="机器人账号")
    nickname: str = Field(default="", description="机器人昵称")
    heartbeat_interval: int = Field(default=0, description="心跳间隔（毫秒）")
    connected_at: DateTimeStr | None = Field(default=None, description="最近一次建立连接的时间")
    last_event_time: DateTimeStr | None = Field(default=None, description="最近一次收到事件的时间")
    recv_count: int = Field(default=0, description="累计接收消息数")
    send_count: int = Field(default=0, description="累计发送消息数")
    reconnect_count: int = Field(default=0, description="累计重连次数")
    queue_size: int = Field(default=0, description="待处理队列长度")


class WsSendResultOutSchema(BaseModel):
    """发送消息结果"""

    message_id: int | None = Field(default=None, description="服务端返回的消息ID")
    echo: str = Field(default="", description="请求回显标识")


class MessageRecordCreateSchema(BaseModel):
    """消息记录创建模型"""

    direction: str = Field(..., max_length=8, description="方向（recv:接收 send:发送）")
    message_type: str = Field(..., max_length=16, description="消息类型（group/private/meta/notice/request/heartbeat/unknown）")
    sub_type: str = Field(default="", max_length=16, description="子类型（normal/friend/connect/heartbeat/message_sent 等）")
    message_id: int | None = Field(default=None, description="外部消息ID")
    self_id: int | None = Field(default=None, description="机器人账号")
    user_id: int | None = Field(default=None, description="发送者/目标用户ID")
    group_id: int | None = Field(default=None, description="群ID")
    group_name: str = Field(default="", max_length=128, description="群名称")
    nickname: str = Field(default="", max_length=64, description="发送者昵称")
    card: str = Field(default="", max_length=64, description="群名片")
    role: str = Field(default="", max_length=16, description="群内角色")
    raw_message: str = Field(default="", description="纯文本内容")
    message: list[dict[str, Any]] | None = Field(default=None, description="消息段数组")
    event_time: DateTimeStr | None = Field(default=None, description="事件发生时间")


class MessageRecordUpdateSchema(BaseModel):
    """消息记录更新模型（预留：状态修正等）"""

    status: int | None = Field(default=None, ge=0, le=1, description="状态(0:正常 1:异常)")


class MessageRecordOutSchema(MessageRecordCreateSchema, BaseSchema):
    """消息记录响应模型"""

    model_config = ConfigDict(from_attributes=True)


class MessageRecordQueryParam(BaseQueryParam):
    """消息记录查询参数"""

    direction: str | None = Field(default=None, max_length=8, description="方向（recv/send）", json_schema_extra={"q": "eq"})
    message_type: str | None = Field(default=None, max_length=16, description="消息类型", json_schema_extra={"q": "eq"})
    group_id: int | None = Field(default=None, description="群ID", json_schema_extra={"q": "eq"})
    user_id: int | None = Field(default=None, description="用户ID", json_schema_extra={"q": "eq"})
    raw_message: str | None = Field(default=None, max_length=255, description="内容关键字", json_schema_extra={"q": "like"})
