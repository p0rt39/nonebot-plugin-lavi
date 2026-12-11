from typing import TYPE_CHECKING, Any, cast

import pytest

if TYPE_CHECKING:
    from nonebot.adapters import Event
    from nonebot.adapters.onebot.v11 import Bot


class _RecordingBot:
    self_id = "10000"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_api(self, api: str, **data: Any) -> dict[str, int]:
        self.calls.append((api, data))
        return {"message_id": 42}


def test_build_node_wraps_text_and_reuses_message() -> None:
    from nonebot.adapters.onebot.v11 import Message, MessageSegment

    from nonebot_plugin_lavi.forward import build_node

    text_node = build_node("第一条", user_id=10001, nickname="甲")
    assert text_node.type == "node"
    assert text_node.data["user_id"] == "10001"
    assert text_node.data["nickname"] == "甲"
    assert text_node.data["content"] == Message("第一条")

    content = Message("带图") + MessageSegment.image("a.png")
    message_node = build_node(content, user_id="10002", nickname="乙")
    assert message_node.data["content"] is content


async def test_send_forward_group_event_uses_group_api() -> None:
    from fake import fake_group_message_event_v11
    from nonebot.adapters.onebot.v11 import Message

    from nonebot_plugin_lavi.forward import build_node, send_forward

    bot = _RecordingBot()
    event = fake_group_message_event_v11(group_id=87654321)
    custom = build_node("自定义", user_id=20002, nickname="乙")

    result = await send_forward(
        cast("Bot", bot),
        event,
        [custom, "默认身份"],
    )

    assert result == {"message_id": 42}
    assert len(bot.calls) == 1
    api, data = bot.calls[0]
    assert api == "send_group_forward_msg"
    assert data["group_id"] == 87654321
    messages = data["messages"]
    assert messages[0] is custom
    assert messages[1].type == "node"
    assert messages[1].data["user_id"] == "10000"
    assert messages[1].data["nickname"] == "LaVI"
    assert messages[1].data["content"] == Message("默认身份")


async def test_send_forward_private_event_uses_private_api() -> None:
    from fake import fake_private_message_event_v11

    from nonebot_plugin_lavi.forward import send_forward

    bot = _RecordingBot()
    event = fake_private_message_event_v11(user_id=10)

    await send_forward(
        cast("Bot", bot),
        event,
        ["单独发送"],
        user_id=30003,
        nickname="丙",
    )

    api, data = bot.calls[0]
    assert api == "send_private_forward_msg"
    assert data["user_id"] == 10
    assert data["messages"][0].data["user_id"] == "30003"
    assert data["messages"][0].data["nickname"] == "丙"


async def test_send_forward_rejects_empty_or_single_content() -> None:
    from fake import fake_private_message_event_v11

    from nonebot_plugin_lavi.forward import send_forward

    bot = _RecordingBot()
    event = fake_private_message_event_v11()

    with pytest.raises(ValueError, match="at least one node"):
        await send_forward(cast("Bot", bot), event, [])
    with pytest.raises(TypeError, match="sequence of messages"):
        await send_forward(cast("Bot", bot), event, "单条消息")
    assert bot.calls == []


async def test_send_forward_if_supported_skips_other_adapters() -> None:
    from nonebot_plugin_lavi.forward import send_forward_if_supported

    bot = _RecordingBot()

    assert (
        await send_forward_if_supported(
            cast("Bot", bot),
            cast("Event", object()),
            ["不会发送"],
        )
        is False
    )
    assert bot.calls == []
