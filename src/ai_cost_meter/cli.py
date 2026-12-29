"""入口。読むだけで、記録には何も書かない。通信もしない。"""
import argparse
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .count import PACKED, as_model, by_size, cost, load_prices, price_of, summary
from .jobs import JobError, per_done, read_jobs
from .reader import read_calls


def _usd(v):
    return f"${v:,.2f}" if v >= 0.1 or v == 0 else f"${v:.4f}"


def _share(v, total):
    return f"{v / total * 100:.0f}%" if total else "-"


def _day(s):
    return datetime.fromisoformat(s).astimezone()


def show(prices, calls, bad, out):
    s = summary(prices, calls)
    p = lambda *a: print(*a, file=out)
    p(f"期間: {calls[0].at.astimezone():%Y-%m-%d} 〜 {calls[-1].at.astimezone():%Y-%m-%d} / 問い合わせ {s['calls']:,} 回")
    p(f"定価での合計: {_usd(s['total'])}(値段の表は {prices['checked']} に確認)")
    p("  定額プランの請求額ではありません。使った量を、同じものさしで比べるための数字です。")
    p(f"入力のうち、キャッシュから読めた割合: {s['hit'] * 100:.1f}%")
    p("\n[何にかかったか]")
    for k, v in sorted(s["kinds"].items(), key=lambda x: -x[1]):
        p(f"  {k}: {_usd(v)} ({_share(v, s['total'])})")
    p("  「新しく読む」には、キャッシュが切れて取りなおした分も入ります。")
    p("\n[どのモデルで]")
    for k, (n, v) in sorted(s["models"].items(), key=lambda x: -x[1][1]):
        p(f"  {k}: {n:,} 回 {_usd(v)} ({_share(v, s['total'])}) 1回 {_usd(v / n)}")
    p("\n[どこで]")
    for k, (n, v) in sorted(s["places"].items(), key=lambda x: -x[1][1]):
        p(f"  {k}: {n:,} 回 {_usd(v)} ({_share(v, s['total'])})")
    p("\n[会話の長さと、1回の費用]")
    for name, n, v, r in by_size(prices, calls):
        p(f"  {name}: {n:,} 回 ({_share(v * n, s['total'])}) 1回 {_usd(v)}(うち、安く読みなおす分 {_usd(r)})")
    packed = s["misses"].pop(PACKED, None)
    p("\n[もう一度はじめから読んだ回と、余計にかかった額]")
    for k, (n, v) in sorted(s["misses"].items(), key=lambda x: -x[1][1]):
        p(f"  {k}: {n} 回 {_usd(v)} ({_share(v, s['total'])})")
    if not s["misses"]:
        p("  ありません")
    if packed:   # 圧縮は、そのあとの会話が短くなる得もあるので、余計な額には入れない
        p(f"会話の圧縮: {packed[0]} 回。圧縮した会話を読みこむのに {_usd(packed[1])}(そのあとの1回1回は安くなります)")
    for k, n in s["unknown"].items():
        p(f"\n注意: {k} は値段の表に無いので、{n} 回を合計に入れていません。")
    if bad:
        p(f"\n注意: 読めなかった行が {bad} 行あります(書きかけで切れた行など。問い合わせの回数に比べて少なければ、気にしなくて大丈夫です)。")


def show_jobs(jobs, rest, unpriced, out):
    p = lambda *a: print(*a, file=out)
    p("\n[仕事ごと]")
    for j in jobs:
        tries = " → ".join(f"{t.result} {_usd(t.cost)}" for t in j.tries)
        p(f"  {j.name}({j.kind}): {tries} = {_usd(j.total)}")
        for w in j.unknown:
            p(f"    注意: {w}ので、下の「1件あたり」に入れていません")
    p("\n[完了1件あたり(やり直しと中断も入れて割る)]")
    for kind, (n, done, tries, total, per) in per_done(jobs).items():
        p(f"  {kind}: {n} 件中 {done} 件完了 / {tries} 回試した / 合計 {_usd(total)} / 1件 {_usd(per) if per is not None else '完了がないので出せません'}")
    if not any(not j.unknown for j in jobs):
        p("  費用の分かる仕事がありません")
    p(f"どの仕事にも入らなかった問い合わせ: {rest:,} 回")
    if unpriced:
        p(f"注意: 値段の表に無いモデルの {unpriced} 回は、仕事の費用に入れていません。")


def show_sessions(prices, calls, out):
    box = {}
    for c in calls:
        b = box.setdefault(c.session, [c.at, c.at, 0, 0.0, 0])
        b[1] = c.at
        b[2] += 1
        b[3] += sum((cost(prices, c) or {}).values())
        b[4] = max(b[4], c.prompt)
    print("\n[会話ごと(高い順に10)]", file=out)
    for k, (a, b, n, v, top) in sorted(box.items(), key=lambda x: -x[1][3])[:10]:
        print(f"  {k[:8]}: {a.astimezone():%m-%d %H:%M} 〜 {b.astimezone():%m-%d %H:%M} / {n:,} 回 / {_usd(v)} / いちばん長いとき {top:,}", file=out)


def _waiting():
    """記録が多いと1分を超える。止まったと思われないように、進み具合を画面の側(標準エラー)に出す。"""
    last = time.monotonic()

    def tick(i, n):
        nonlocal last
        if i == 0:
            print(f"記録を数えています({n:,} ファイル)。多いと1〜2分かかります", file=sys.stderr, flush=True)
        elif time.monotonic() - last >= 10:
            last = time.monotonic()
            print(f"  {i:,} / {n:,} ファイル", file=sys.stderr, flush=True)
    return tick


def main(argv=None, out=None):
    out = out or sys.stdout
    a = argparse.ArgumentParser(prog="ai-cost-meter", description="Claude Code の手元の記録から、費用と余計にかかった理由を数えます。読むだけです。")
    a.add_argument("folder", help="記録のフォルダー(~/.claude/projects/ の下。見本は sample-data/logs)")
    a.add_argument("--from", dest="since", metavar="日付", help="この日から(2026-12-01)")
    a.add_argument("--to", dest="until", metavar="日付", help="この日の前まで")
    a.add_argument("--jobs", metavar="CSV", help="仕事の控え。完了1件あたりを出す")
    a.add_argument("--sessions", action="store_true", help="会話ごとの一覧も出す")
    a.add_argument("--if-model", metavar="モデル", help="同じ量を、別のモデルの値段で数えなおす")
    a.add_argument("--prices", metavar="TOML", help="値段の表を差し替える")
    o = a.parse_args(argv)
    try:
        if not Path(o.folder).expanduser().is_dir():
            raise JobError(f"フォルダーが見つかりません: {o.folder}")
        prices = load_prices(o.prices)
        calls, bad = read_calls(o.folder, _waiting())
        if o.since:
            calls = [c for c in calls if c.at >= _day(o.since)]
        if o.until:
            calls = [c for c in calls if c.at < _day(o.until)]
        if not calls:
            raise JobError("この範囲に、AI への問い合わせの記録がありません")
        show(prices, calls, bad, out)
        if o.if_model:
            if price_of(prices, o.if_model) is None:
                raise JobError(f"値段の表に無いモデルです: {o.if_model}")
            known = [c for c in calls if price_of(prices, c.model)]
            now = summary(prices, [replace(c, fast=False) for c in known])["total"]
            other = summary(prices, as_model(known, o.if_model))["total"]
            print(f"\n同じ量を {o.if_model} の値段にすると: {_usd(now)} → {_usd(other)}(速いモードの割増は外して比較。使う量はモデルで変わるので、目安です)", file=out)
        if o.sessions:
            show_sessions(prices, calls, out)
        if o.jobs:
            show_jobs(*read_jobs(o.jobs, prices, calls), out)
    except (JobError, OSError, ValueError, KeyError) as e:
        print(f"止めました: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
