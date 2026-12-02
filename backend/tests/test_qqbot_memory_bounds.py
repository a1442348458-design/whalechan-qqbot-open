from unittest.mock import AsyncMock

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage
from PIL import Image

from app.modules.qqbot.core.ai_chat import COMPACT_EVERY_TURNS, QqBotAiChat
from qq_plugins.petpet import plugin as petpet


@pytest.mark.asyncio
async def test_real_agent_compacts_checkpoints_and_retains_recent_turns():
    config = {"api_key": "test", "model": "test"}
    chat = QqBotAiChat(tool_provider=lambda: [], config_provider=AsyncMock(return_value=config))
    agent = create_agent(FakeListChatModel(responses=["reply"]), [], checkpointer=chat._checkpointer)
    chat._get_agent = lambda _: agent
    first = [{"type": "text", "text": "turn 0"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]
    for i in range(COMPACT_EVERY_TURNS):
        assert await chat.chat(first if i == 0 else f"turn {i}", conversation_key="group:1") == "reply"
    assert not chat._checkpointer.storage.get("group:1")
    assert len([m for m in chat._carryover["group:1"] if isinstance(m, HumanMessage)]) == 6
    assert "turn 0" not in str(chat._carryover["group:1"])
    assert await chat.chat("next", conversation_key="group:1") == "reply"
    checkpoint = chat._checkpointer.get_tuple({"configurable": {"thread_id": "group:1"}})
    messages = checkpoint.checkpoint["channel_values"]["messages"]
    assert any(isinstance(m, HumanMessage) and m.content == "turn 7" for m in messages)
    assert any(isinstance(m, HumanMessage) and m.content == "next" for m in messages)
    chat.clear_conversation("group:1")
    assert "group:1" not in chat._carryover and "group:1" not in chat._turn_counts


@pytest.mark.asyncio
async def test_avatar_cache_expires_and_is_bounded(monkeypatch):
    petpet._avatar_cache.clear()
    clock = [1000.0]
    monkeypatch.setattr(petpet.time, "time", lambda: clock[0])
    monkeypatch.setattr(petpet.PetpetPlugin, "_download_avatar", AsyncMock(side_effect=lambda _: Image.new("RGBA", (8, 8))))
    instance = object.__new__(petpet.PetpetPlugin)
    for qq in range(petpet._AVATAR_CACHE_MAX + 1):
        await instance._fetch_avatar(qq)
    assert len(petpet._avatar_cache) == petpet._AVATAR_CACHE_MAX
    assert 0 not in petpet._avatar_cache
    clock[0] += petpet._AVATAR_CACHE_TTL + 1
    await instance._fetch_avatar(1000)
    assert list(petpet._avatar_cache) == [1000]
    petpet._avatar_cache.clear()
