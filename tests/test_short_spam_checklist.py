"""Spam that hid from the bot: a casino pitch inside a Telegram checklist, and
"SMASH IT 🔥" from a bait profile that /spam refused because it was too short to learn from."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from aiogram.filters import CommandObject
from aiogram.types import Message

from zyroguard import commands
from zyroguard.pipeline import message_text, process
from zyroguard.rules import check_bio, load_rules

from .test_pipeline_e2e import ADMIN, CHAT, app, msg  # noqa: F401

BAIT = 910
CASINO = {"title": "Get $200 for free at our casino.", "tasks": [
    {"id": 1, "text": "Our casino is giving away $200 absolutely free to mark its opening."},
    {"id": 2, "text": "Go into our bot and press the start button"},
    {"id": 3, "text": "@TrumpuserBot Go to the bot and get a bonus"}]}


def _checklist(user_id: int, message_id: int = 400) -> Message:
    return Message.model_validate({
        "message_id": message_id, "date": int(datetime.now(timezone.utc).timestamp()),
        "chat": {"id": CHAT, "type": "supergroup", "title": "Test group"},
        "from": {"id": user_id, "is_bot": False, "first_name": "Jose", "last_name": "Hill"},
        "checklist": CASINO})


def test_checklist_and_poll_text_is_read():
    text = message_text(_checklist(BAIT))
    assert "casino" in text and "@TrumpuserBot" in text and text.startswith("Get $200")
    poll = msg("", poll={"id": "p", "question": "Free USDT, who wants it?", "options": [
        {"persistent_id": "a", "text": "DM @payoutbot", "voter_count": 0},
        {"persistent_id": "b", "text": "no", "voter_count": 0}], "total_voter_count": 0, "is_closed": False,
        "is_anonymous": True, "type": "regular", "allows_multiple_answers": False, "allows_revoting": False,
        "members_only": False})
    assert "Free USDT" in message_text(poll) and "@payoutbot" in message_text(poll)


async def test_casino_checklist_is_removed(app):  # noqa: F811
    await process(app, _checklist(BAIT))
    assert "delete_message" in app.bot.names()
    row = (await app.store.recent_audit(CHAT, 1))[0]
    assert "@TrumpuserBot" in (row.text_excerpt or "")


@pytest.fixture
async def said(app, monkeypatch):  # noqa: F811
    replies: list[str] = []

    async def reply(self, text, **kw):
        replies.append(text)
    monkeypatch.setattr(Message, "reply", reply)
    return replies


def _reply_to(text: str, user_id: int, message_id: int = 420) -> dict:
    return {"reply_to_message": {
        "message_id": message_id, "date": int(datetime.now(timezone.utc).timestamp()),
        "chat": {"id": CHAT, "type": "supergroup", "title": "Test group"},
        "from": {"id": user_id, "is_bot": False, "first_name": "Bella", "username": "bella_00009"},
        "text": text}}


async def test_spam_on_a_short_message_removes_it_and_strikes_the_sender(app, said):  # noqa: F811
    m = msg("/spam", user_id=ADMIN, message_id=421, **_reply_to("SMASH IT 🔥", BAIT))
    await commands.cmd_spam(m, app, CommandObject(prefix="/", command="spam", args=None))
    deleted = [c[1][1] for c in app.bot.calls if c[0] == "delete_message"]
    assert deleted == [420, 421]
    assert "restrict_chat_member" in app.bot.names()            # strike 1 on the default ladder: mute 24h
    assert await app.store.active_strikes(CHAT, BAIT) == 1
    assert "account is the spam" in said[-1] and "@bella_00009 got a strike" in said[-1]


async def test_spam_on_a_short_admin_message_is_refused(app, said):  # noqa: F811
    m = msg("/spam", user_id=ADMIN, message_id=423, **_reply_to("gm", ADMIN, message_id=422))
    await commands.cmd_spam(m, app, CommandObject(prefix="/", command="spam", args=None))
    assert "delete_message" not in app.bot.names() and "admin" in said[-1]


def test_bot_handle_in_a_bio_but_not_an_email():
    rules = load_rules(Path(__file__).resolve().parents[1] / "zyroguard" / "rules.yaml")
    assert check_bio("@trumpcas_bot", rules)
    assert check_bio("casino here @TrumpuserBot", rules)
    assert check_bio("mail me a@robot.com", rules) is None
    assert check_bio("Your favorite distraction", rules) is None
