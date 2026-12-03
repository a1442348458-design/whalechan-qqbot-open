"""AI 表情包管理子模块 Pydantic 模型。"""

from pydantic import BaseModel, Field


class EmojiDetailsSchema(BaseModel):
    duplicate_of: str = Field(default="", max_length=255)
    description: str = Field(default="", max_length=400)
    ocr: str = Field(default="", max_length=500)
    tone: str = Field(default="", max_length=80)
    usage: str = Field(default="", max_length=400)
    avoid: str = Field(default="", max_length=300)
    status: str = Field(default="ready", pattern=r"^(ready|pending|rejected)$")
    enabled: bool = True
    confidence: float | None = Field(default=None, ge=0, le=1)


class EmojiItemOutSchema(EmojiDetailsSchema):
    """表情包条目（图片 + 含义 + 预览）"""

    file: str = Field(description="文件名（images/ 目录下）")
    image_md5: str = Field(default="", description="原始图片字节的 MD5 编号")
    meaning: str = Field(default="", description="表情含义（如：笑、疑问、生气）")
    tags: list[str] = Field(default_factory=list, description="补充关键词标签")
    data_url: str = Field(default="", description="图片 base64 data URL（用于前端预览）")
    source: str = Field(default="upload", description="upload / collected")
    source_group_id: int | None = None
    source_user_id: int | None = None


class EmojiListOutSchema(BaseModel):
    """表情包列表响应"""

    emojis: list[EmojiItemOutSchema] = Field(default_factory=list, description="表情包列表")
    total: int = Field(default=0, description="表情包数量")


class EmojiUploadOutSchema(BaseModel):
    """表情包上传响应"""

    file: str = Field(description="保存后的文件名，重复上传时返回现有文件名")
    image_md5: str = Field(description="原始图片字节的 MD5 编号")
    already_exists: bool = False


class EmojiSaveSchema(EmojiDetailsSchema):
    """保存表情包含义配置"""

    file: str = Field(..., min_length=1, max_length=255, description="文件名（images/ 目录下）")
    meaning: str = Field(default="", max_length=64, description="表情含义（如：笑、疑问）")
    tags: list[str] = Field(default_factory=list, description="补充关键词标签")


class EmojiDeleteSchema(BaseModel):
    """删除表情包"""

    file: str = Field(..., min_length=1, max_length=255, description="文件名（images/ 目录下）")
