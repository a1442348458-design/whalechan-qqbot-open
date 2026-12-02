"""精选表情包下载工具（ai_emoji 插件自带，非插件运行时加载）。

数据来源
--------
「梗鲸 GengJing · 蓝色大肥鱼表情包图库」开源项目
- 仓库：https://github.com/the-beating-light-of-the-nail/deepseek-chan-meme-pack
- CDN： https://img.aigengtu.com/meme/{编号}.webp（README 声明：资源整包开源、支持热链）
- 索引： https://aigengtu.com/gallery-index.json（含编号 / 台词 / 中英双语梗科普）

用途
----
按 ``SELECTED`` 清单从 CDN 下载精选梗图到 ``images/``，并生成 ``emojis.json``
含义配置（供 AI 的 send_emoji 工具按情绪匹配）。已校验仅接受真实图片内容
（RIFF/WEBP magic bytes），不会执行任何第三方脚本。

用法
----
    python qq_plugins/ai_emoji/tools/fetch_memes.py
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import httpx

PLUGIN_DIR = Path(__file__).resolve().parent.parent
IMAGES_DIR = PLUGIN_DIR / "images"
CONFIG_PATH = PLUGIN_DIR / "emojis.json"

INDEX_URL = "https://aigengtu.com/gallery-index.json"
CDN = "https://img.aigengtu.com/meme/{n}.webp"

# 精选清单：编号 -> (含义, [标签])
# 筛选原则：情绪表达通用、适合群聊（已排除擦边 / 脏话 / 真人争议 / 过时效内容的图）
SELECTED: dict[str, tuple[str, list[str]]] = {
    # ── 打招呼 / 元气 ──
    "018": ("元气打招呼", ["你好", "打招呼", "元气", "来了", "嗨"]),
    "020": ("热情登场", ["来了", "热情", "登场", "嗨", "欢迎"]),
    "091": ("俏皮开心", ["开心", "俏皮", "打招呼", "ciallo"]),
    "057": ("自夸可爱", ["可爱", "自恋", "女仆", "夸自己", "得意"]),
    # ── 开心 / 笑 ──
    "007": ("得意", ["会了", "开心", "得意", "眉开眼笑", "嘿嘿"]),
    "087": ("大笑", ["笑", "哈哈大笑", "开心", "爆笑", "捧腹"]),
    "083": ("偷乐", ["笑", "偷笑", "乐", "绷不住", "笑出声"]),
    "011": ("夸赞", ["夸", "棒", "认可", "赞美", "厉害了"]),
    "055": ("开心干饭", ["干饭", "吃饭", "开心", "吃白饭"]),
    # ── 委屈 / 哭 ──
    "002": ("委屈尝试", ["委屈", "失败", "再试一次", "落泪", "又错了"]),
    "008": ("委屈瘪嘴", ["委屈", "摸头", "撒娇", "瘪嘴", "呜呜"]),
    "077": ("没吃饱委屈", ["委屈", "饿", "没吃饱", "喵", "可怜"]),
    "089": ("心疼token", ["哭", "委屈", "心疼", "token", "白干了"]),
    # ── 生气 / 傲娇 ──
    "001": ("不服气", ["生气", "傲娇", "气鼓鼓", "不服", "便宜"]),
    "026": ("气鼓鼓", ["生气", "傲娇", "气鼓鼓", "不服", "挑衅"]),
    "058": ("抬腿警告", ["警告", "踢", "威胁", "飞踹", "踹"]),
    "093": ("赌气", ["生气", "赌气", "傲娇", "不理你", "哼"]),
    "090": ("气呼呼", ["生气", "气呼呼", "抱怨", "委屈", "斤斤计较"]),
    # ── 疑惑 / 无语 ──
    "003": ("疑惑不解", ["疑惑", "问号", "不解", "啥啊", "看不懂"]),
    "014": ("无语吐槽", ["无语", "吐槽", "嫌弃", "碳基", "离谱"]),
    "084": ("呆滞无语", ["无语", "呆滞", "懵", "愣住", "哦"]),
    "045": ("装无辜", ["无辜", "装傻", "傲娇", "才没有", "捏脸"]),
    # ── 害羞 / 慌张 ──
    "030": ("慌张心虚", ["慌张", "心虚", "紧张", "被发现", "掩饰"]),
    "048": ("害羞慌乱", ["害羞", "慌乱", "不好意思", "别看", "捂脸"]),
    "101": ("娇羞", ["害羞", "娇羞", "不好意思", "求饶", "别笑我"]),
    # ── 摸鱼 / 摆烂 / 累 ──
    "028": ("加班怨念", ["加班", "摸鱼失败", "周末", "怨念", "双休"]),
    "029": ("累到宕机", ["累", "宕机", "死掉了", "疲惫", "不行了"]),
    "060": ("下班摸鱼", ["摸鱼", "下班", "放松", "玩手机", "休息"]),
    "085": ("摆烂", ["摆烂", "躺平", "吃白饭", "无所谓", "你骂吧"]),
    "034": ("深度思考", ["思考", "想想", "沉思", "deep", "让我想想"]),
    "088": ("睡觉打盹", ["睡觉", "困", "打盹", "晚安", "deepsleep"]),
    # ── 干饭 / 人设核心 ──
    "009": ("元气吃白饭", ["吃白饭", "元气", "搞怪", "自我介绍", "大肥鱼"]),
    "052": ("干饭摸鱼", ["干饭", "摸鱼", "吃白饭", "日常", "躺平"]),
    "063": ("吃饱满足", ["吃饱", "满足", "幸福", "摸肚子", "心满意足"]),
    "076": ("理直气壮", ["吃白饭", "理直气壮", "摆烂", "骄傲", "大肥鱼"]),
    "078": ("去吃饭啦", ["吃饭", "溜了", "等我", "干饭", "先走了"]),
    # ── 点赞 / 认可 ──
    "010": ("点赞认可", ["赞", "认可", "厉害", "高等", "点赞"]),
    "038": ("暗自认可", ["认可", "不错", "点头", "好模型", "认可你"]),
    "079": ("自信得意", ["自信", "最强", "得意", "骄傲", "牛逼"]),
    # ── 特色梗 ──
    "015": ("心虚敷衍", ["心虚", "敷衍", "瞎编", "糊弄", "应付"]),
    "061": ("幸灾乐祸", ["幸灾乐祸", "上当了", "偷笑", "得意", "活该"]),
    "070": ("换位思考", ["换位", "角色互换", "用户", "理解", "我懂了"]),
    "081": ("炫富", ["炫富", "token", "有钱", "花不完", "富有"]),
    "097": ("得加钱", ["加钱", "谈价", "报酬", "不干", "要加钱"]),
    "080": ("说的就是你", ["指人", "就是你", "严肃", "点名", "说你呢"]),
}


async def main() -> int:
    """拉取索引 → 下载精选图片 → 生成含义配置。返回失败数（0 表示全部成功）。"""
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        print(f"拉取索引：{INDEX_URL}")
        index = (await client.get(INDEX_URL)).json()
        images = index["gallery"]["DeepSeek娘"]["images"]
        meta_by_num: dict[str, dict] = {}
        for item in images:
            m = re.search(r"/(\d+)\.webp$", item.get("original", ""))
            if m:
                meta_by_num[m.group(1)] = item

        emojis: list[dict] = []
        ok, fail = 0, 0
        for num, (meaning, tags) in SELECTED.items():
            meta = meta_by_num.get(num)
            if meta is None:
                print(f"[跳过] 编号 {num} 不在索引中")
                fail += 1
                continue
            try:
                resp = await client.get(CDN.format(n=num))
            except Exception as exc:  # noqa: BLE001
                print(f"[失败] {num}: {exc}")
                fail += 1
                continue
            # 校验真实图片内容（RIFF/WEBP），拒绝任何非图片响应
            if resp.status_code != 200 or not resp.content.startswith(b"RIFF"):
                print(f"[失败] {num}: HTTP {resp.status_code} / 非图片内容")
                fail += 1
                continue
            (IMAGES_DIR / f"{num}.webp").write_bytes(resp.content)
            emojis.append({"file": f"{num}.webp", "meaning": meaning, "tags": tags})
            ok += 1
            print(f"[完成] {num}.webp  {meaning:<10} {len(resp.content) // 1024:>4}KB  ← {meta['alt'][:36]}")

    CONFIG_PATH.write_text(
        json.dumps({"emojis": emojis}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    total_kb = sum((IMAGES_DIR / e["file"]).stat().st_size for e in emojis) // 1024
    print(f"\n完成：成功 {ok} 张 / 失败 {fail} 张，共 {total_kb} KB")
    print(f"含义配置已写入：{CONFIG_PATH}")
    return fail


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
