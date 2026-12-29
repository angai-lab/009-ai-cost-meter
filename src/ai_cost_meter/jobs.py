"""仕事の控え(jobs.csv)に、費用を付ける。1件終わるごとの費用は、やり直しと失敗も入れて割る。"""
import csv
import io
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .count import cost

RESULTS = ("完了", "やり直し", "中断")


class JobError(Exception):
    pass


@dataclass
class Try:
    result: str
    cost: float
    calls: int
    unpriced: int


@dataclass
class Job:
    name: str
    kind: str
    tries: list = field(default_factory=list)

    @property
    def done(self):
        return any(t.result == "完了" for t in self.tries)

    @property
    def total(self):
        return sum(t.cost for t in self.tries)

    @property
    def unknown(self):
        """費用が分からない理由。1つでもあれば、1件あたりに入れない(0円の完了が混ざると、安く見える)。"""
        out = []
        if any(not t.calls and not t.unpriced for t in self.tries):
            out.append("記録の無い時間がある")
        if any(t.unpriced for t in self.tries):
            out.append("値段の表に無いモデルを使っている")
        return out


def _rows(path):
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp932")     # 日本語の Excel が保存した CSV
    return list(csv.DictReader(io.StringIO(text, newline="")))


def _when(text, row, name):
    try:
        t = datetime.fromisoformat(text.strip())
    except ValueError:
        raise JobError(f"jobs.csv の {row} 行目:「{name}」は 2026-12-29 10:00 の形で書いてください") from None
    return t.astimezone()   # 書いた時刻は、このパソコンの時刻とみなす


def read_jobs(path, prices, calls):
    rows = _rows(path)
    need = {"仕事", "種類", "開始", "終了", "結果"}
    if not rows or not need <= set(rows[0]):
        raise JobError("jobs.csv の1行目を「仕事,種類,開始,終了,結果,会話」にして、2行目から書いてください")
    spans, jobs, used, unpriced = [], {}, set(), 0
    for n, r in enumerate(rows, 2):
        if None in r.values():
            raise JobError(f"jobs.csv の {n} 行目: 欄が足りません")
        if r["結果"].strip() not in RESULTS:
            raise JobError(f"jobs.csv の {n} 行目:「結果」は {'・'.join(RESULTS)} のどれかにしてください")
        a, b = _when(r["開始"], n, "開始"), _when(r["終了"], n, "終了")
        if b <= a:
            raise JobError(f"jobs.csv の {n} 行目:「終了」が「開始」より前です")
        spans.append((a, b, (r.get("会話") or "").strip(), r, n))
    for a, b, talk, r, n in sorted(spans, key=lambda s: s[0]):
        money = count = none = 0
        for i, c in enumerate(calls):
            if not (a <= c.at < b) or (talk and not c.session.startswith(talk)):
                continue
            if i in used:    # 同じ問い合わせを2つの仕事に付けると、合計が実際より大きくなる
                raise JobError(f"jobs.csv の {n} 行目: 時間がほかの行と重なっています。「会話」の欄で分けてください")
            used.add(i)
            k = cost(prices, c)
            if k is None:
                unpriced += 1
                none += 1
                continue
            money += sum(k.values())
            count += 1
        name, kind = r["仕事"].strip(), r["種類"].strip()
        j = jobs.setdefault(name, Job(name, kind))
        if j.kind != kind:
            raise JobError(f"jobs.csv の {n} 行目:「{name}」の種類が、ほかの行とちがいます")
        if j.done:
            raise JobError(f"jobs.csv の {n} 行目:「{name}」は、もう完了しています。別の仕事なら名前に日付を付け、同じ仕事の続きなら前の行を「やり直し」にしてください")
        j.tries.append(Try(r["結果"].strip(), money, count, none))
    return list(jobs.values()), len(calls) - len(used), unpriced


def per_done(jobs):
    """種類ごとに (件数, 完了, 試した回数, 費用の合計, 完了1件あたり)。完了が0なら None。"""
    box = {}
    for j in jobs:
        if j.unknown:
            continue
        b = box.setdefault(j.kind, [0, 0, 0, 0.0])
        b[0] += 1
        b[1] += j.done
        b[2] += len(j.tries)
        b[3] += j.total
    return {k: (*b, b[3] / b[1] if b[1] else None) for k, b in box.items()}
