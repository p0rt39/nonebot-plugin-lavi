"""OneBot V11 merged-forward helpers.

The OneBot adapter is an optional dependency, so it is imported inside the
functions. Importing this module never requires the adapter.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from collections.abc import Sequence

from nonebot.adapters import Bot as BaseBot
from nonebot.adapters import Event

if TYPE_CHECKING:
    from nonebot.adapters.onebot.v11 import Bot as OneBotV11Bot
    from nonebot.adapters.onebot.v11 import Message, MessageSegment
    from nonebot.adapters.onebot.v11 import MessageEvent as OneBotV11MessageEvent


def build_node(
    content: str | Message | MessageSegment,
    *,
    user_id: int | str,
    nickname: str,
) -> MessageSegment:
    """Build one custom merged-forward node containing ``content``."""
    from nonebot.adapters.onebot.v11 import Message, MessageSegment

    if not isinstance(content, Message):
        content = Message(content)
    return MessageSegment.node_custom(
        user_id=int(user_id),
        nickname=nickname,
        content=content,
    )


async def send_forward(
    bot: OneBotV11Bot,
    event: OneBotV11MessageEvent,
    contents: Sequence[str | Message | MessageSegment],
    *,
    user_id: int | str | None = None,
    nickname: str = "LaVI",
) -> Any:
    """Send ``contents`` as one merged forward message to the event's chat.

    Each item becomes one node, except an existing ``node`` segment, which is
    reused unchanged. Other items are attributed to ``user_id`` (the bot by
    default) and ``nickname``. Group events use ``send_group_forward_msg``;
    private events use ``send_private_forward_msg``. API errors propagate.
    """
    from nonebot.adapters.onebot.v11 import (
        Message,
        MessageSegment,
        GroupMessageEvent,
    )

    if isinstance(contents, (str, Message, MessageSegment)):
        raise TypeError("contents must be a sequence of messages")

    sender = int(bot.self_id) if user_id is None else int(user_id)
    nodes = [
        content
        if isinstance(content, MessageSegment) and content.type == "node"
        else build_node(content, user_id=sender, nickname=nickname)
        for content in contents
    ]
    if not nodes:
        raise ValueError("a merged forward message requires at least one node")

    if isinstance(event, GroupMessageEvent):
        return await bot.call_api(
            "send_group_forward_msg",
            group_id=event.group_id,
            messages=nodes,
        )
    return await bot.call_api(
        "send_private_forward_msg",
        user_id=event.user_id,
        messages=nodes,
    )


async def send_forward_if_supported(
    bot: BaseBot,
    event: Event,
    contents: Sequence[str | Message | MessageSegment],
    *,
    user_id: int | str | None = None,
    nickname: str = "LaVI",
) -> bool:
    """Send a merged forward only when both targets are OneBot V11.

    Return ``False`` when the adapter is unavailable or the event comes from
    another adapter. API errors propagate to the caller.
    """
    try:
        from nonebot.adapters.onebot.v11 import Bot as OneBotV11Bot
        from nonebot.adapters.onebot.v11 import MessageEvent as OneBotV11MessageEvent
    except ImportError:
        return False
    if not isinstance(bot, OneBotV11Bot) or not isinstance(
        event, OneBotV11MessageEvent
    ):
        return False
    await send_forward(bot, event, contents, user_id=user_id, nickname=nickname)
    return True
