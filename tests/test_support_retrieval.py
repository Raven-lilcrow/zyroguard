import base64
import importlib.util
import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from zyroguard import kb

from .test_similar import WordEmbedder

_spec = importlib.util.spec_from_file_location(
    "support_retrieval", Path(__file__).resolve().parents[1] / "tools" / "support_retrieval.py")
sr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sr)

HELP = """# Help

## Tune-up prices
A basic tune-up costs P650 and a full tune-up costs P1,450.

## Opening hours
We are open Monday to Saturday from 9 to 7.

## Parking
Free parking for six cars in front of the shop.

## Rentals
City bikes rent for P350 per day.
"""


def _index(tmp_path, emb):
    (tmp_path / "help.md").write_text(HELP, encoding="utf-8")
    return sr.index_from_files(emb, tmp_path)


def test_cases_file_format():
    cases = sr.parse_cases("""
# a note
how much is a tune-up?
    P650
    basic tune-up
who owns the shop?
    -
is there parking?
    ?
what about rentals?
""")
    assert [c.question for c in cases] == ["how much is a tune-up?", "who owns the shop?", "is there parking?",
                                           "what about rentals?"]
    assert cases[0].pieces == ["P650", "basic tune-up"] and cases[0].labeled
    assert cases[1].pieces == [] and cases[1].labeled
    assert not cases[2].labeled and not cases[3].labeled
    with pytest.raises(ValueError):
        sr.parse_cases("    P650\nhow much?")


def test_check_finds_the_right_section(tmp_path):
    emb = WordEmbedder()
    idx = _index(tmp_path, emb)
    case = sr.parse_cases("how much is a basic tune-up?\n    P650")[0]
    out = sr.check(idx, emb.embed([case.question])[0], case)
    assert out.rank == 1 and out.gate and out.reached
    assert "Tune-up prices" in idx.headings[out.hits[0].row]


def test_off_topic_question_is_stopped(tmp_path):
    emb = WordEmbedder()
    idx = _index(tmp_path, emb)
    case = sr.parse_cases("football match score yesterday\n    -")[0]
    out = sr.check(idx, emb.embed([case.question])[0], case)
    assert out.rank is None and not out.gate and not out.reached


def test_a_low_ranked_section_does_not_reach_claude_in_a_big_file_set(tmp_path, monkeypatch):
    emb = WordEmbedder()
    idx = _index(tmp_path, emb)
    monkeypatch.setattr(kb, "SMALL_KB_CHARS", 0)     # search instead of sending everything
    monkeypatch.setattr(kb, "TOP_K", 1)              # the best section and its neighbours only
    case = sr.parse_cases("how much is a basic tune-up?\n    Free parking")[0]
    out = sr.check(idx, emb.embed([case.question])[0], case)
    assert out.gate and out.rank > 1 and not out.reached


def test_a_label_found_nowhere_is_reported(tmp_path):
    emb = WordEmbedder()
    idx = _index(tmp_path, emb)
    case = sr.parse_cases("how much is a basic tune-up?\n    P999")[0]
    out = sr.check(idx, emb.embed([case.question])[0], case)
    assert out.rank is None
    assert sr.score([out])["bad_label"] == ["how much is a basic tune-up?"]


def test_score_counts():
    def o(pieces, rank, gate, reached):
        return sr.Outcome(sr.Case("q", pieces, True), [], gate, rank, reached)
    s = sr.score([o(["a"], 1, True, True), o(["a"], 3, True, True), o(["a"], 12, False, False),
                  o([], None, True, False), o([], None, False, False)], top_k=8)
    assert s == {"answerable": 3, "reached": 2, "first": 1, "top3": 2, "top_k": 2, "stopped": 1,
                 "not_in_files": 2, "sent_anyway": 1, "bad_label": []}


def _snapshot(emb, vectors=None):
    texts = ["A basic tune-up costs P650.", "Free parking for six cars."]
    vecs = vectors if vectors is not None else emb.embed(texts)
    return {"title": "Shop", "chat_id": -1, "model": emb.model, "taken": "2026-10-29T00:00:00+00:00",
            "sections": [{"doc_id": 1, "seq": i, "name": "help.md", "heading": None, "text": t,
                          "vector": base64.b64encode(vecs[i].astype(np.float32).tobytes()).decode()}
                         for i, t in enumerate(texts)],
            "questions": [{"ts": "2026-10-20T01:00:00", "question": "how much is a tune-up?", "outcome": "answered",
                           "best": 0.5},
                          {"ts": "2026-10-21T01:00:00", "question": "How much is  a tune-up?",
                           "outcome": "answered", "best": 0.5},
                          {"ts": "2026-10-22T01:00:00", "question": "is there parking", "outcome": "no_match",
                           "best": 0.1}]}


def test_snapshot_index_uses_the_stored_vectors_for_the_same_model():
    emb = WordEmbedder()
    stored = np.eye(2, 256, dtype=np.float32)        # not what the word model would make
    idx = sr.index_from_snapshot(emb, _snapshot(emb, stored))
    assert np.array_equal(idx.vecs, stored)
    other = WordEmbedder()
    other.model = "another-model"
    again = sr.index_from_snapshot(other, _snapshot(emb, stored))
    assert np.allclose(again.vecs, emb.embed(["A basic tune-up costs P650.", "Free parking for six cars."]))


def test_template_lists_each_real_question_once(tmp_path, capsys):
    path = tmp_path / "snap.json"
    path.write_text(json.dumps(_snapshot(WordEmbedder())), encoding="utf-8")
    sr.template(str(path))
    cases = sr.parse_cases(capsys.readouterr().out)
    assert [c.question for c in cases] == ["how much is a tune-up?", "is there parking"]
    assert not any(c.labeled for c in cases)


def test_snapshot_reads_one_group_and_no_member_ids(tmp_path, monkeypatch, capsys):
    path = tmp_path / "z.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE chats (chat_id INTEGER, title TEXT);
        CREATE TABLE kb_documents (id INTEGER PRIMARY KEY, chat_id INTEGER, name TEXT);
        CREATE TABLE kb_chunks (id INTEGER PRIMARY KEY, chat_id INTEGER, doc_id INTEGER, seq INTEGER,
                                heading TEXT, text TEXT, vector BLOB, model TEXT);
        CREATE TABLE kb_questions (id INTEGER PRIMARY KEY, ts TEXT, chat_id INTEGER, user_id INTEGER,
                                   question TEXT, outcome TEXT, best REAL);
        INSERT INTO chats VALUES (-1, 'Bike Shop Riders'), (-2, 'Coffee Club');
        INSERT INTO kb_documents VALUES (1, -1, 'bikes.md'), (2, -2, 'coffee.md');
    """)
    vec = np.arange(4, dtype=np.float32).tobytes()
    db.executemany("INSERT INTO kb_chunks(chat_id, doc_id, seq, heading, text, vector, model) VALUES (?,?,?,?,?,?,?)",
                   [(-1, 1, 0, "Prices", "Tune-up P650", vec, "m1"), (-1, 1, 1, None, "Old", vec, "m0"),
                    (-1, 1, 2, "Hours", "9 to 7", vec, "m1"), (-2, 2, 0, None, "Espresso", vec, "m1")])
    db.executemany("INSERT INTO kb_questions(ts, chat_id, user_id, question, outcome, best) VALUES (?,?,?,?,?,?)",
                   [("2026-10-20", -1, 555, "price?", "answered", 0.4), ("2026-10-20", -2, 777, "beans?",
                                                                           "answered", 0.4)])
    db.commit()
    db.close()
    monkeypatch.setenv("DB_PATH", str(path))
    sr.snapshot("bike")
    snap = json.loads(capsys.readouterr().out)
    assert snap["title"] == "Bike Shop Riders" and snap["model"] == "m1"
    assert [s["text"] for s in snap["sections"]] == ["Tune-up P650", "9 to 7"]
    assert base64.b64decode(snap["sections"][0]["vector"]) == vec
    assert snap["questions"] == [{"ts": "2026-10-20", "question": "price?", "outcome": "answered", "best": 0.4}]
    assert "555" not in json.dumps(snap)
    with pytest.raises(SystemExit):
        sr.snapshot("o")                             # both titles have an o in them
