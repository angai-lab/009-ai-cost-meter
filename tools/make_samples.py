#!/usr/bin/env python3
"""架空の記録と仕事の控えを作る。正解(truth.json)は、下の表の数から手計算と同じ式で出す(ツールは使わない)。"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "sample-data"
JST = timezone(timedelta(hours=9))
DAY = datetime(2026, 12, 1, tzinfo=JST)
OPUS, SONNET = "claude-opus-5-6", "claude-sonnet-5-6"
# (会話, 時:分, モデル, 1時間キャッシュへの書き込み, 読みなおし, 出力, うち考える) — 単位は千トークン
CALLS = [
    ("aaaa1111", "09:00", OPUS, 40, 0, 1, 0),
    ("aaaa1111", "09:05", OPUS, 10, 40, 2, 1),
    ("aaaa1111", "09:10", OPUS, 10, 50, 3, 1),     # ここまで: 見積A 1回目(やり直し)
    ("aaaa1111", "11:00", OPUS, 65, 0, 2, 0),      # 110分あいて、60千を読みなおした
    ("aaaa1111", "11:05", OPUS, 5, 65, 2, 0),      # 見積A 2回目(完了)
    ("bbbb2222", "13:00", SONNET, 40, 0, 1, 0),
    ("bbbb2222", "13:04", SONNET, 5, 40, 1, 0),    # 見積B(完了)
    ("cccc3333", "15:00", SONNET, 40, 0, 1, 0),
    ("cccc3333", "15:03", OPUS, 42, 0, 1, 0),      # 途中でモデルを替えて、40千を読みなおした。見積C(中断)
]
PRICE = {OPUS: (8.0, 0.20, 20.0), SONNET: (4.0, 0.10, 10.0)}   # 1時間の書き込み・読みなおし・出力(100万あたりドル)
JOBS = [("見積A", "09:00", "10:00", "やり直し"), ("見積A", "11:00", "12:00", "完了"),
        ("見積B", "13:00", "14:00", "完了"), ("見積C", "15:00", "16:00", "中断")]


def at(hm):
    h, m = map(int, hm.split(":"))
    return DAY + timedelta(hours=h, minutes=m)


def yen(c):
    w, r, o = PRICE[c[2]]
    return (c[3] * w + c[4] * r + c[5] * o) / 1000


def main():
    logs = OUT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    for s in sorted({c[0] for c in CALLS}):
        lines = []
        for n, c in enumerate(CALLS):
            if c[0] != s:
                continue
            lines.append(json.dumps({
                "type": "assistant", "timestamp": at(c[1]).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "sessionId": s, "isSidechain": False,
                "message": {"id": f"sample-{n}", "model": c[2], "content": [{"type": "text", "text": "(架空の返事)"}], "usage": {
                    "input_tokens": 0, "cache_creation_input_tokens": c[3] * 1000, "cache_read_input_tokens": c[4] * 1000,
                    "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": c[3] * 1000},
                    "output_tokens": c[5] * 1000, "output_tokens_details": {"thinking_tokens": c[6] * 1000}, "speed": "standard"}}}, ensure_ascii=False))
        (logs / f"{s}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rows = ["仕事,種類,開始,終了,結果,会話"]
    # 見本は、どの国のパソコンでも同じ答えになるように、時差まで書いておく
    rows += [f"{n},見積,2026-12-01 {a}+09:00,2026-12-01 {b}+09:00,{r}," for n, a, b, r in JOBS]
    (OUT / "jobs.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    total = sum(map(yen, CALLS))
    truth = {"total": round(total, 6), "done": sum(r == "完了" for *_, r in JOBS), "per_done": round(total / 2, 6),
             "gap_extra": round(60 * (8.0 - 0.20) / 1000, 6), "model_extra": round(40 * (8.0 - 0.20) / 1000, 6)}
    (OUT / "truth.json").write_text(json.dumps(truth, indent=1) + "\n", encoding="utf-8")
    print(truth)


if __name__ == "__main__":
    main()
