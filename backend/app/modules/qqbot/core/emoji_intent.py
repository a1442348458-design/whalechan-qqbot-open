"""只从真实发言识别表情收藏请求，供消息路由和工具共同使用。"""

import re


def is_collection_request(message) -> bool:
    """群聊须实际 @ 本机器人；模型推断、转述和图片文字都不能授权。"""
    if message.message_type != "private" and (not message.self_id or not any(
        seg.type == "at" and str(seg.data.get("qq")) == str(message.self_id) for seg in message.message
    )):
        return False
    text = message.plain_text.strip()[:500]
    verbs = r"加入|添加|收录|收藏|收集|保存|存下|存起来|存入|存到|收下|学会"
    if re.search(r"怎么实现|如何实现|什么意思|是什么|怎么样|会不会|功能|原理|逻辑", text):
        return False
    if re.search(r"黑名单|白名单|订阅|好友|文件|文档|聊天记录|群聊|群组|这个群|管理员", text) and not re.search(r"表情|图片|图库", text):
        return False
    if re.search(rf"(?:不要|别|不许|禁止|停止|不用|无需|不能|不想|别再).{{0,12}}(?:{verbs})", text.replace("能不能", "能")):
        return False
    request = re.match(rf"^(?:(?:请|帮我|帮忙|麻烦你?|给我|能不能|能|可以|你|把|将|我想|我要|希望你|拜托|这张|这个|这些|这几张)\s*){{0,6}}(?:{verbs})", text)
    object_first = re.match(rf"^(?:请|帮我|麻烦你?|能不能|可以|你)?(?:把|将|这张|这个|这些|这几张).{{0,60}}(?:{verbs})", text)
    bare_request = re.fullmatch(r"(?:(?:请|帮我|麻烦你|帮忙)\s*)?(?:收藏|收集|保存|收下)(?:一下|下来|起来|吧|了|！|!|。|\s)*", text)
    image_reference = re.search(r"表情|图片|图库|这张|这个|这些|这几张|这幅|它", text)
    if (request or object_first) and (image_reference or bare_request):
        return True

    # 「以后用」不是「现在发」；仅匹配直接请求，避免把闲聊或非图片对象当成收藏授权。
    who = r"(?:(?:请|麻烦你?|希望你|你)\s*){0,2}"
    attached = any(seg.type in {"image", "reply"} for seg in message.message)
    bare_ref = r"这张|它|这个" if attached else r"这张|它"
    image = rf"(?:(?:这张|这个|这幅|刚发的)\s*(?:表情包?|图片|图)|{bare_ref})"
    future = r"(?:以后|之后|下次|今后)"
    use = r"(?:使用|用上?|发)"
    ending = r"(?:来回复|回复我|聊天时)?\s*(?:吧|哦|啊|呀|可以吗|吗)?[。！!？?～~\s]*"
    return bool(re.fullmatch(rf"{who}{future}\s*(?:你\s*)?(?:就\s*)?{use}\s*{image}{ending}", text)
                or re.fullmatch(rf"{who}(?:把\s*{image}\s*(?:留着|留到)?|记住\s*{image})\s*[,，]?\s*{future}\s*(?:再|就)?\s*{use}{ending}", text))
