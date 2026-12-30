import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ai_cost_meter.cli import main
from ai_cost_meter.count import PACKED, by_size, cost, load_prices, misses, price_of, summary
from ai_cost_meter.jobs import JobError, per_done, read_jobs
from ai_cost_meter.reader import read_calls

T0 = datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc)
P = load_prices()
SAMPLES = Path(__file__).resolve().parent.parent / "sample-data"


def line(n, minute, *, model="claude-opus-5-6", plain=0, w5=0, w1=0, read=0, out=0, think=0, sub=False, session="s1", speed="standard"):
    return json.dumps({"type": "assistant", "timestamp": (T0 + timedelta(minutes=minute)).isoformat().replace("+00:00", "Z"),
                       "sessionId": session, "isSidechain": sub, "message": {"id": f"m{n}", "model": model,
                       "content": [{"type": "text", "text": "ひみつの文"}], "usage": {
                           "input_tokens": plain, "cache_creation_input_tokens": w5 + w1, "cache_read_input_tokens": read,
                           "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1},
                           "output_tokens": out, "output_tokens_details": {"thinking_tokens": think}, "speed": speed}}}, ensure_ascii=False)


COMPACT = json.dumps({"type": "system", "subtype": "compact_boundary"})


def save(d, *lines, name="s1.jsonl"):
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return read_calls(d)


def whys(calls):
    return [(w, lost) for _, w, lost, _ in misses(P, calls)]


def test_値段は種類ごとにかける(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, plain=1_000_000, w5=1_000_000, w1=1_000_000, read=1_000_000, out=1_000_000, think=400_000))
    k = cost(P, calls[0])
    assert k["新しく読む"] == pytest.approx(4 + 5 + 8)
    assert k["安く読みなおす"] == pytest.approx(0.2)
    assert (k["考える"], k["書く"]) == (pytest.approx(8), pytest.approx(12))


def test_同じ返事が何行あっても1回(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=100, out=5), line(1, 0, w1=100, out=50))
    assert [c.output for c in calls] == [50]


def test_続きから開いた会話に写った分は数えない(tmp_path):
    save(tmp_path, line(1, 0, w1=100, out=5))
    calls, _ = save(tmp_path, line(1, 0, w1=100, out=5), line(2, 1, read=100, out=5, session="s2"), name="s2.jsonl")
    assert len(calls) == 2


def test_画面の都合の行と壊れた行(tmp_path):
    calls, bad = save(tmp_path, line(1, 0, model="<synthetic>"), '{"usage": こわれ', '["usage"]', line(2, 1, out=1))
    assert (len(calls), bad) == (1, 2)


def test_haikuは10万を超えると5倍(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, model="claude-haiku-5-5", read=100_000), line(2, 1, model="claude-haiku-5-5", read=100_001))
    a, b = (cost(P, c)["安く読みなおす"] for c in calls)
    assert b / a == pytest.approx(5, rel=1e-3)


def test_速いモードは2倍(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, out=100), line(2, 1, out=100, speed="fast"))
    assert cost(P, calls[1])["書く"] == pytest.approx(2 * cost(P, calls[0])["書く"])


def test_ふつうに続く会話は読みなおしではない(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=100_000), line(2, 30, read=100_000, w1=2_000), line(3, 80, read=102_000, w1=500))
    assert whys(calls) == []


def test_間が空いた(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=100_000), line(2, 61, w1=101_000))
    assert whys(calls) == [("間が空いた", 100_000)]
    extra = misses(P, calls)[0][3]
    assert extra == pytest.approx(100_000 * (8 - 0.2) / 1e6)


def test_サブエージェントは5分で切れる(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w5=50_000, sub=True), line(2, 6, w5=51_000, sub=True))
    assert whys(calls) == [("間が空いた", 50_000)]


def test_モデルを替えた(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=100_000), line(2, 1, w1=100_000, model="claude-sonnet-5-6"))
    assert whys(calls) == [("途中でモデルを替えた", 100_000)]


def test_圧縮は余計な額と分ける(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=300_000), COMPACT, line(2, 1, read=20_000, w1=30_000), line(3, 2, read=50_000, w1=100))
    assert whys(calls) == [(PACKED, 30_000)]


def test_短い会話は理由を分けない(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=19_999), line(2, 90, w1=19_999))
    assert whys(calls) == []


def test_値段の表に無いモデルは黙って捨てない(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, model="other-1", out=10), line(2, 1, out=10))
    s = summary(P, calls)
    assert s["unknown"] == {"other-1": 1} and s["total"] == pytest.approx(10 * 20 / 1e6)


def test_合計は内訳と合う(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=70_000, out=100), line(2, 1, read=70_000, w1=9_000, out=300, think=50), line(3, 2, w5=999, sub=True, model="claude-haiku-5-5"))
    s = summary(P, calls)
    for k in ("models", "places"):
        assert sum(v for _, v in s[k].values()) == pytest.approx(s["total"])
    assert sum(s["kinds"].values()) == pytest.approx(s["total"])
    assert sum(n for _, n, _, _ in by_size(P, calls)) == 3


def jobs_csv(d, *rows):
    p = d / "jobs.csv"
    p.write_text("仕事,種類,開始,終了,結果,会話\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return p


def at(minute):
    return (T0 + timedelta(minutes=minute)).astimezone().strftime("%Y-%m-%d %H:%M")


def test_完了1件あたりは失敗も入れて割る(tmp_path):
    calls, _ = save(tmp_path / "logs", line(1, 0, out=1_000), line(2, 10, out=2_000), line(3, 20, out=3_000), line(4, 99, out=9))
    p = jobs_csv(tmp_path, f"A,見積,{at(0)},{at(5)},やり直し,", f"A,見積,{at(10)},{at(15)},完了,", f"B,見積,{at(20)},{at(25)},中断,")
    jobs, rest, unpriced = read_jobs(p, P, calls)
    assert per_done(jobs)["見積"] == (2, 1, 3, pytest.approx(0.12), pytest.approx(0.12))
    assert (rest, unpriced) == (1, 0)


def test_完了がなければ1件あたりは出さない(tmp_path):
    calls, _ = save(tmp_path / "logs", line(1, 0, out=10))
    jobs, *_ = read_jobs(jobs_csv(tmp_path, f"A,見積,{at(0)},{at(5)},中断,"), P, calls)
    assert per_done(jobs)["見積"][-1] is None


def test_同じ時間は会話で分ける(tmp_path):
    save(tmp_path / "logs", line(1, 0, out=1_000))
    calls, _ = save(tmp_path / "logs", line(2, 0, out=2_000, session="s2"), name="s2.jsonl")
    with pytest.raises(JobError, match="重なって"):
        read_jobs(jobs_csv(tmp_path, f"A,x,{at(0)},{at(5)},完了,", f"B,x,{at(0)},{at(5)},完了,"), P, calls)
    jobs, *_ = read_jobs(jobs_csv(tmp_path, f"A,x,{at(0)},{at(5)},完了,s1", f"B,x,{at(0)},{at(5)},完了,s2"), P, calls)
    assert [j.total for j in jobs] == [pytest.approx(0.02), pytest.approx(0.04)]


@pytest.mark.parametrize("row,word", [("A,x,きのう,2026-12-01 10:00,完了,", "開始"), ("A,x,2026-12-01 10:00,2026-12-01 09:00,完了,", "前"), ("A,x,2026-12-01 10:00,2026-12-01 11:00,できた,", "結果"), ("A,x", "欄")])
def test_控えの書きまちがいは行を言う(tmp_path, row, word):
    with pytest.raises(JobError, match="2 行目") as e:
        read_jobs(jobs_csv(tmp_path, row), P, [])
    assert word in str(e.value)


HEAD = "仕事,種類,開始,終了,結果,会話"


def row(name, minute, talk="", more=""):
    return f"{name},x,{at(minute)},{at(minute + 5)},完了,{talk}{more}"


def stopped(d, text):
    """止まったときの文を返す。控えに書いた値が文に出ていないことも、毎回見る。"""
    p = d / "jobs.csv"
    p.write_text(text, encoding="utf-8")
    before = p.read_bytes()
    with pytest.raises(JobError) as e:
        read_jobs(p, P, [])
    assert p.read_bytes() == before
    assert "ひみつ" not in str(e.value)
    return str(e.value)


@pytest.mark.parametrize("head,bad", [
    (HEAD, row("ひみつA", 10, "s1,ひみつ")),               # 会話の番号を2つ書いた
    (HEAD, row("ひみつA", 10, "", ",")),                   # 余りが空
    (HEAD, row("ひみつA,ひみつB", 10)),                    # 名前の中のカンマで、右の欄が全部ずれた
    ("仕事,種類,開始,終了,結果", row("ひみつA", 10, "ひみつ")),  # 見出しに「会話」が無い
])
def test_見出しより欄の多い行は止める(tmp_path, head, bad):
    first = row("前", 0) if head == HEAD else row("前", 0)[:-1]
    assert "3 行目: 欄が見出しより多い" in stopped(tmp_path, f"{head}\n{first}\n{bad}\n")


@pytest.mark.parametrize("rows", [
    [row("A", 10, '"ひみつ'), row("B", 20), row("C", 30)],             # 1つ: ファイルの終わりまで飲み込む
    [row("A", 10, '"'), row("B", 20, '"'), row("C", 30)],              # 2つ: 対になり、csv は誤りにしない
    [row("A", 10, '"ひみつ'), row('B"', 20), row("C", 30)],
    [row('"ひみつA', 10), row('B"', 20), row("C", 30)],
    [row("A", 10, '"'), row("B", 20), row("C", 30, '"')],              # 2行を飲み込む
    ['"' + row("A", 10)[:-4] + '","完了,', 'B,x"' + row("B", 20)[3:]],  # 4つ: 飲み込んだカンマが、改行の無い値にも分かれる
    [row("A", 10, '"ひみつ')],                                          # 最後の行。飲み込む行が無く、値の形では分からない
])
def test_閉じていない引用符は止める(tmp_path, rows):
    why = stopped(tmp_path, "\n".join([HEAD, row("前", 0), *rows]) + "\n")
    assert "3 行目から始まる行" in why and "引用符" in why


def test_見出しの閉じていない引用符も止める(tmp_path):
    assert "1 行目から始まる行" in stopped(tmp_path, f'{HEAD},"メモ\n{row("A", 0)},"\n{row("B", 10)},\n')


def test_行番号は空の行と値の中の改行も数える(tmp_path):
    text = f'{HEAD},メモ\n{row("A", 0)},"1つめ\n2つめ"\n\nひみつ,x\n'
    assert "5 行目: 欄が足りません" in stopped(tmp_path, text)


def test_正しく囲んだ値はそのまま読む(tmp_path):
    p = tmp_path / "jobs.csv"
    p.write_text(f'{HEAD},メモ\n{row(chr(34) + "A,1" + chr(34), 0)},"1つめ\n2つめ, ""急ぎ"""\n{row("B", 10)},\n', encoding="utf-8")
    assert [j.name for j in read_jobs(p, P, [])[0]] == ["A,1", "B"]


def test_画面に会話の文を出さず記録も変えない(tmp_path, capsys):
    save(tmp_path / "logs", line(1, 0, w1=30_000, out=10), line(2, 70, w1=30_000, out=10))
    f = tmp_path / "logs" / "s1.jsonl"
    before = f.read_bytes(), f.stat().st_mtime_ns
    out = io.StringIO()
    assert main([str(tmp_path / "logs"), "--sessions", "--if-model", "claude-sonnet-5-6"], out) == 0
    assert "ひみつ" not in out.getvalue() + "".join(capsys.readouterr())
    assert (f.read_bytes(), f.stat().st_mtime_ns) == before
    assert "間が空いた: 1 回" in out.getvalue()


@pytest.mark.parametrize("args", [["ない"], ["logs", "--from", "2030-01-01"], ["logs", "--if-model", "zzz"], ["logs", "--jobs", "ない.csv"], ["logs", "--from", "きょう"]])
def test_止まったら2(tmp_path, monkeypatch, capsys, args):
    monkeypatch.chdir(tmp_path)
    save(tmp_path / "logs", line(1, 0, out=10))
    assert main(args, io.StringIO()) == 2
    assert "止めました" in capsys.readouterr().err


def test_見本は手計算の正解と合う():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "sample-data"
    truth = json.loads((root / "truth.json").read_text())
    calls, bad = read_calls(root / "logs")
    s = summary(P, calls)
    jobs, rest, _ = read_jobs(root / "jobs.csv", P, calls)
    n, done, tries, total, per = per_done(jobs)["見積"]
    assert (bad, rest, n, done, tries) == (0, 0, 3, truth["done"], 4)
    assert s["total"] == pytest.approx(truth["total"]) == pytest.approx(total)
    assert per == pytest.approx(truth["per_done"])
    assert s["misses"]["間が空いた"][1] == pytest.approx(truth["gap_extra"])
    assert s["misses"]["途中でモデルを替えた"][1] == pytest.approx(truth["model_extra"])


def test_似た名前の別のモデルに値段を当てない():
    assert price_of(P, "claude-opus-4-5-20251101") == P["models"]["claude-opus-4-5"]
    assert price_of(P, "claude-opus-5-9") is None


def test_記録の無い完了は1件あたりに入れない(tmp_path):
    calls, _ = save(tmp_path / "logs", line(1, 0, out=1_000), line(2, 10, model="other-1", out=1))
    p = jobs_csv(tmp_path, f"A,x,{at(0)},{at(5)},完了,", f"B,x,{at(50)},{at(55)},完了,", f"C,x,{at(10)},{at(15)},完了,")
    jobs, *_ = read_jobs(p, P, calls)
    assert per_done(jobs) == {"x": (1, 1, 1, pytest.approx(0.02), pytest.approx(0.02))}
    assert {j.name: j.unknown for j in jobs} == {"A": [], "B": ["記録の無い時間がある"], "C": ["値段の表に無いモデルを使っている"]}


@pytest.mark.parametrize("kind,word", [("x", "もう完了"), ("y", "種類")])
def test_同じ名前を黙ってまとめない(tmp_path, kind, word):
    with pytest.raises(JobError, match=word):
        read_jobs(jobs_csv(tmp_path, f"週次,x,{at(0)},{at(5)},完了,", f"週次,{kind},{at(10)},{at(15)},完了,"), P, [])


def test_Excelで保存した控えも読む(tmp_path):
    calls, _ = save(tmp_path / "logs", line(1, 0, out=1_000))
    p = jobs_csv(tmp_path, f"見積,表,{at(0)},{at(5)},完了,")
    p.write_bytes(p.read_text(encoding="utf-8").encode("cp932"))
    assert read_jobs(p, P, calls)[0][0].name == "見積"


def test_写しから続けた会話でも間が空いたを見つける(tmp_path):
    save(tmp_path, line(1, 0, w1=300_000), name="z.jsonl")
    calls, _ = save(tmp_path, line(1, 0, w1=300_000, session="s2"), line(2, 180, w1=301_000, session="s2"), name="a.jsonl")
    assert whys(calls) == [("間が空いた", 300_000)]
    assert [c.session for c in calls] == ["s1", "s2"]


def test_切れたあとにモデルを替えたら間が空いた(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w1=100_000), line(2, 180, w1=100_000, model="claude-sonnet-5-6"))
    assert whys(calls) == [("間が空いた", 100_000)]


def test_5分のキャッシュは読むだけの回のあとも5分(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, w5=100_000), line(2, 1, read=100_000), line(3, 11, w5=100_000))
    assert whys(calls) == [("間が空いた", 100_000)]


def test_キャッシュなしの余計な額は入力の値段(tmp_path):
    calls, _ = save(tmp_path, line(1, 0, plain=100_000), line(2, 1, plain=100_000))
    assert misses(P, calls)[0][3] == pytest.approx(100_000 * (4 - 0.2) / 1e6)


def test_こわれた行は飛ばして数える(tmp_path):
    naive = json.loads(line(1, 0)); naive["timestamp"] = "2026-12-01T00:00:00"
    odd = json.loads(line(2, 0)); odd["message"]["usage"]["cache_creation"] = [1]
    calls, bad = save(tmp_path, json.dumps(naive), json.dumps(odd), '{"type": "assi', line(3, 1, out=1))
    assert (len(calls), bad) == (1, 3)


def test_別のモデルとの比べは同じ回どうし(tmp_path):
    save(tmp_path / "logs", line(1, 0, out=100_000, speed="fast"), line(2, 1, model="other-1", out=100_000))
    out = io.StringIO()
    main([str(tmp_path / "logs"), "--if-model", "claude-sonnet-5-6"], out)
    assert "$2.00 → $1.00" in out.getvalue()


def test_数えている間は進み具合を画面の側だけに出す(capsys):
    out = io.StringIO()
    assert main([str(SAMPLES / "logs")], out) == 0
    assert "数えています(3 ファイル)" in capsys.readouterr().err
    assert "数えています" not in out.getvalue()


def test_長さごとの割合は足すと全部になる():
    out = io.StringIO()
    main([str(SAMPLES / "logs")], out)
    part = out.getvalue().split("[会話の長さと、1回の費用]")[1].split("[")[0]
    assert abs(sum(int(x) for x in re.findall(r"回 \((\d+)%\)", part)) - 100) <= 2
