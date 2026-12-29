"""Claude Code の記録(.jsonl)から、数だけを取り出す。会話の文は、持ち出さない。"""
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class Call:
    """AI への1回の問い合わせ。"""
    at: datetime
    session: str
    thread: str        # 会話の流れ1本。サブエージェントは別の流れになる
    sub: bool
    model: str
    fast: bool
    plain: int         # キャッシュを使わなかった入力
    write_5m: int
    write_1h: int
    read: int
    output: int
    thinking: int
    after_compact: bool = False   # 直前に会話の圧縮があった
    keep: int = 3600              # キャッシュが残る秒数
    before: "Call | None" = field(default=None, repr=False)   # 同じ流れの、1つ前の回

    @property
    def prompt(self):
        return self.plain + self.write_5m + self.write_1h + self.read


def _time(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("時差がない")
    return t


def _born(path):
    s = path.stat()
    return getattr(s, "st_birthtime", s.st_mtime), str(path)


def read_calls(folder, tick=lambda i, n: None):
    """フォルダーの下の記録を全部読む。戻り値は (問い合わせの一覧, 読めなかった行の数)。"""
    found, bad = {}, 0
    # 写しより元のほうが先に作られる。先に作られたファイルから読み、元の会話の分として数える
    paths = sorted(Path(folder).expanduser().rglob("*.jsonl"), key=_born)
    for i, path in enumerate(paths):
        tick(i, len(paths))
        compacted, last = False, {}
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.strip() and not line.rstrip().endswith("}"):    # 書きかけで切れた行
                    bad += 1
                    continue
                # 記録は数百MBになるので、関係のない行は JSON として開く前に落とす
                if '"usage"' not in line and "compact_boundary" not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                if not isinstance(d, dict):
                    continue
                if d.get("subtype") == "compact_boundary":
                    compacted = True
                    continue
                m = d.get("message")
                if d.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("usage"), dict):
                    continue
                model = str(m.get("model") or "")
                if not model or model.startswith("<"):     # 画面の都合で足された行。問い合わせではない
                    continue
                u = m["usage"]
                try:
                    made = u.get("cache_creation") or {}
                    total = int(u.get("cache_creation_input_tokens") or 0)
                    w1 = int(made.get("ephemeral_1h_input_tokens") or 0)
                    c = Call(
                        at=_time(d["timestamp"]), session=str(d.get("sessionId") or path.stem),
                        thread=str(path), sub=bool(d.get("isSidechain")), model=model,
                        fast=u.get("speed") == "fast",
                        plain=int(u.get("input_tokens") or 0), write_5m=max(0, total - w1), write_1h=w1,
                        read=int(u.get("cache_read_input_tokens") or 0), output=int(u.get("output_tokens") or 0),
                        thinking=int((u.get("output_tokens_details") or {}).get("thinking_tokens") or 0),
                        after_compact=compacted)
                except (AttributeError, KeyError, TypeError, ValueError):
                    bad += 1
                    continue
                key = m.get("id") or d.get("uuid")
                # 1回の返事が何行にも分かれ、同じ数が繰り返し書かれる。続きから開いた会話には、前の記録も写る。
                # どちらも同じ番号なので、1回だけ数える(出力は、書き終わりの行がいちばん大きい)
                if key in found:
                    old = found[key]
                    old.output = max(old.output, c.output)
                    old.thinking = max(old.thinking, c.thinking)
                    c = old
                else:
                    b = last.get(c.sub)
                    c.before = b
                    c.keep = 3600 if c.write_1h else 300 if c.write_5m else b.keep if b else 300 if c.sub else 3600
                    found[key] = c
                last[c.sub] = c    # 写しの行も、続きの回にとっては「1つ前」
                compacted = False
    return sorted(found.values(), key=lambda c: c.at), bad
