"""/del: admins and trusted members (/allow) remove one message by replying to it.
Trusted members get only this, never an admin's message, and a group can switch it off."""
from datetime import datetime, timezone

import pytest
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import Message

from zyroguard import commands

from .test_pipeline_e2e import ADMIN, CHAT, app, msg  # noqa: F401

TRUSTED = 901
MEMBER = 902


def _reply_to(text: str, user_id: int, message_id: int = 300) -> dict:
    return {"reply_to_message": {
        "message_id": message_id, "date": int(datetime.now(timezone.utc).timestamp()),
        "chat": {"id": CHAT, "type": "supergroup", "title": "Test group"},
        "from": {"id": user_id, "is_bot": False, "first_name": "Kim", "username": "kimspam"},
        "text": text}}


@pytest.fixture
async def said(app, monkeypatch):  # noqa: F811
    await app.store.allow_user(CHAT, TRUSTED, ADMIN)
    replies: list[str] = []

    async def reply(self, text, **kw):
        replies.append(text)
    monkeypatch.setattr(Message, "reply", reply)
    return replies


def _deleted(app) -> list[int]:  # noqa: F811
    return [c[1][1] for c in app.bot.calls if c[0] == "delete_message"]


async def test_trusted_member_removes_a_message(app, said):  # noqa: F811
    await commands.cmd_del(msg("/del", user_id=TRUSTED, message_id=301,
                               **_reply_to("Hey team @rfh4bot", MEMBER)), app)
    assert _deleted(app) == [300, 301]          # the message, then the /del itself
    row = (await app.store.recent_audit(CHAT, 1))[0]
    assert (row.source, row.action, row.actor_id, row.user_id) == ("admin", "delete", TRUSTED, MEMBER)
    assert row.reason == "removed by a trusted member with /del" and said == []
    assert await app.store.active_strikes(CHAT, MEMBER) == 0


async def test_trusted_member_cannot_remove_an_admins_message(app, said):  # noqa: F811
    await commands.cmd_del(msg("/del", user_id=TRUSTED, message_id=302, **_reply_to("welcome all", ADMIN)), app)
    assert _deleted(app) == [] and "only an admin can remove it" in said[-1]


async def test_admin_can_remove_anything_and_is_told_to_reply(app, said):  # noqa: F811
    await commands.cmd_del(msg("/del", user_id=ADMIN, message_id=303, **_reply_to("hello", TRUSTED)), app)
    assert _deleted(app) == [300, 303]
    assert (await app.store.recent_audit(CHAT, 1))[0].reason == "removed by an admin with /del"
    await commands.cmd_del(msg("/del", user_id=ADMIN, message_id=304), app)
    assert "Reply to the message" in said[-1]


async def test_members_and_switched_off_groups_are_skipped(app, said):  # noqa: F811
    with pytest.raises(SkipHandler):
        await commands.cmd_del(msg("/del", user_id=MEMBER, message_id=305, **_reply_to("hi", TRUSTED)), app)
    await app.settings.set(CHAT, "trusted_delete", "off", ADMIN)
    with pytest.raises(SkipHandler):
        await commands.cmd_del(msg("/del", user_id=TRUSTED, message_id=306, **_reply_to("hi", MEMBER)), app)
    assert _deleted(app) == [] and said == []
