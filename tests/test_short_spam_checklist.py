"""Spam that hid from the bot: a casino pitch inside a Telegram checklist, and
"SMASH IT 🔥" from a bait profile that /spam refused because it was too short to learn from.
Since 2026-12-07 /spam on such a message ("Lfgooooo", "Smashhh it 🔥", "My bio") turns the exact
wording into a custom rule for the group, so the next one is removed by itself."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from aiogram.filters import CommandObject
from aiogram.types import Message

from zyroguard import commands
from zyroguard.pipeline import message_text, process
from zyroguard.rules import check_bio, load_rules

from .test_pipeline_e2e import ADMIN, CHAT, SPAMMER, app, msg  # noqa: F401

BAIT = 910
OTHER = 920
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


def _deleted(app) -> list[int]:
    return [c[1][1] for c in app.bot.calls if c[0] == "delete_message"]


async def _spam_reply(app, text: str, user_id: int = BAIT, message_id: int = 420, cmd: str = "spam") -> None:
    m = msg(f"/{cmd}", user_id=ADMIN, message_id=message_id + 1, **_reply_to(text, user_id, message_id))
    handler = commands.cmd_spam if cmd == "spam" else commands.cmd_notspam
    await handler(m, app, CommandObject(prefix="/", command=cmd, args=None))


async def test_spam_on_a_short_message_removes_it_and_strikes_the_sender(app, said):  # noqa: F811
    await _spam_reply(app, "SMASH IT 🔥")
    assert _deleted(app) == [420, 421]
    assert "restrict_chat_member" in app.bot.names()            # strike 1 on the default ladder: mute 24h
    assert await app.store.active_strikes(CHAT, BAIT) == 1
    assert "Learned rule #1" in said[-1] and "@bella_00009 got a strike" in said[-1] and "/rule del 1" in said[-1]
    rows = await app.store.list_rules(CHAT)
    assert len(rows) == 1 and rows[0]["action"] is None and rows[0]["note"] == 'learned from /spam: "SMASH IT 🔥"'


async def test_spam_on_a_short_admin_message_is_refused(app, said):  # noqa: F811
    await _spam_reply(app, "gm", ADMIN, message_id=422)
    assert "delete_message" not in app.bot.names() and "admin" in said[-1]
    assert await app.store.list_rules(CHAT) == []


@pytest.mark.parametrize("taught, again, left_alone", [
    ("Lfgooooo", ["LFGOOOO 🔥🔥", "lfgo", "L f g o o"], ["lfg", "lfgo and more", "anyone up for a game tonight?"]),
    ("Smashhh it 🔥", ["Smash it", "SMASHHH IT!!!", "sm4sh 1t", "ꜱᴍᴀꜱʜ ɪᴛ"], ["I smash my alarm every morning", "smash or pass"]),
    ("My bio", ["🔥 My Bio 🔥", "mybio", "MY B1O"], ["my bio is updated", "check my bio"]),
])
async def test_spam_on_a_short_message_teaches_the_wording_for_the_group(app, said, taught, again, left_alone):  # noqa: F811
    """Raven's screenshot of 2026-12-07: bait profiles posting "Lfgooooo", "Smashhh it 🔥" and
    "My bio", none of which the rules or the meaning match (15 characters or more) could catch."""
    await _spam_reply(app, taught)
    assert "Learned rule #1" in said[-1]
    for i, text in enumerate(again):
        app.bot.calls.clear()
        await process(app, msg(text, user_id=SPAMMER, message_id=500 + i))
        assert _deleted(app) == [500 + i], text
        row = (await app.store.recent_audit(CHAT, 1))[0]
        assert row.reason == f'custom rule: learned from /spam: "{taught}"' and row.user_id == SPAMMER, text
    assert await app.store.active_strikes(CHAT, SPAMMER) == 1     # one burst, one strike
    for i, text in enumerate(left_alone):
        app.bot.calls.clear()
        await process(app, msg(text, user_id=OTHER, message_id=600 + i))
        assert "delete_message" not in app.bot.names(), text


async def test_spam_on_the_same_wording_twice_keeps_one_rule(app, said):  # noqa: F811
    await _spam_reply(app, "Lfgooooo")
    await _spam_reply(app, "LFGOOOOOO 🔥", OTHER, message_id=430)
    assert "Rule #1 already covers" in said[-1] and "@bella_00009 got a strike" in said[-1]
    assert len(await app.store.list_rules(CHAT)) == 1
    assert await app.store.active_strikes(CHAT, OTHER) == 1       # the account still pays for it


async def test_notspam_on_a_short_message_removes_the_learned_rule(app, said):  # noqa: F811
    await _spam_reply(app, "Lfgooooo")
    await _spam_reply(app, "lfgooo", OTHER, message_id=440, cmd="notspam")
    assert "Rule #1 removed" in said[-1] and await app.store.list_rules(CHAT) == []
    assert 441 in _deleted(app) and 440 not in _deleted(app)     # the command goes, the message stays
    app.bot.calls.clear()
    await process(app, msg("LFGOOOO 🔥🔥", user_id=SPAMMER, message_id=450))
    assert "delete_message" not in app.bot.names()
    await _spam_reply(app, "gm gm", OTHER, message_id=460, cmd="notspam")
    assert "no learned rule" in said[-1]


async def test_spam_by_action_number_teaches_a_short_text_too(app):  # noqa: F811
    """The Teach as spam button and /spam <number> use the text saved with the action."""
    aid = await app.store.add_audit(chat_id=CHAT, user_id=BAIT, username="bella_00009", message_id=470, text_hash=None,
                                    text_excerpt="My bio\n[button Open https://t.me/baitbot]", source="judge",
                                    reason="bait", detail=None, action="delete", duration_s=None, expires_at=None,
                                    mode="shadow")
    row = await app.store.get_audit(aid)
    learned, text = await commands.teach_from_action(app, row, "spam", ADMIN)
    assert learned and text.startswith("Learned rule #1 for this group")
    assert _deleted(app) == [470]                                  # shadow left it up; teaching takes it down
    assert (await app.store.list_rules(CHAT))[0]["note"] == 'learned from /spam: "My bio"'
    await process(app, msg("🔥 My Bio 🔥", user_id=SPAMMER, message_id=480))
    assert 480 in _deleted(app)
    learned, text = await commands.teach_from_action(app, row, "ham", ADMIN)
    assert learned and text.startswith("Rule #1 removed") and await app.store.list_rules(CHAT) == []
    learned, text = await commands.teach_from_action(app, row, "ham", ADMIN)
    assert not learned and "no learned rule" in text


async def test_spam_on_emoji_only_strikes_without_a_rule(app, said):  # noqa: F811
    await _spam_reply(app, "🔥🔥🔥")
    assert _deleted(app) == [420, 421] and await app.store.active_strikes(CHAT, BAIT) == 1
    assert "no letters or digits" in said[-1] and await app.store.list_rules(CHAT) == []


def test_bot_handle_in_a_bio_but_not_an_email():
    rules = load_rules(Path(__file__).resolve().parents[1] / "zyroguard" / "rules.yaml")
    assert check_bio("@trumpcas_bot", rules)
    assert check_bio("casino here @TrumpuserBot", rules)
    assert check_bio("mail me a@robot.com", rules) is None
    assert check_bio("Your favorite distraction", rules) is None
