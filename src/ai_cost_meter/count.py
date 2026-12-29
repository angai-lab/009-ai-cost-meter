"""値段をかけ、余計にかかったところを数える。"""
import re
import tomllib
from collections import defaultdict
from dataclasses import replace
from importlib.resources import files
from pathlib import Path

PACKED = "会話を圧縮した"
MISS_MIN = 20_000   # これより短い会話の読みなおしは、金額が小さいので理由を分けない


def load_prices(path=None):
    raw = Path(path).read_text(encoding="utf-8") if path else (files("ai_cost_meter") / "prices.toml").read_text(encoding="utf-8")
    return tomllib.loads(raw)


def price_of(prices, model):
    # 前が同じだけの別のモデル(5 と 5-9 など)に、古い値段を当てない。後ろに付いてよいのは日付だけ
    return prices["models"].get(re.sub(r"-\d{8}$", "", model))


def as_model(calls, model):
    """同じ量を、別のモデルの値段で数えなおすための写し。量はモデルで変わるので、目安にしかならない。"""
    return [replace(c, model=model, fast=False) for c in calls]


def _times(p, c):
    t = p.get("long_times", 1.0) if c.prompt > p.get("long_over", float("inf")) else 1.0
    return t * (2.0 if c.fast else 1.0)


def cost(prices, c):
    """1回の費用を、種類ごとに(ドル)。値段の表に無いモデルは None。"""
    p = price_of(prices, c.model)
    if p is None:
        return None
    t = _times(p, c) / 1_000_000
    return {
        "新しく読む": (c.plain * p["input"] + c.write_5m * p["write_5m"] + c.write_1h * p["write_1h"]) * t,
        "安く読みなおす": c.read * p["read"] * t,
        "考える": min(c.thinking, c.output) * p["output"] * t,
        "書く": max(0, c.output - c.thinking) * p["output"] * t,
    }


def misses(prices, calls):
    """前の回までに読んだものを、もう一度はじめから読んだ回。理由と、余計にかかった額を返す。"""
    out = []
    for c in calls:
        b = c.before
        if b is None or b.prompt < MISS_MIN:
            continue
        # 前の回の入力は、今回も先頭に付く。キャッシュから来なかった分が、読みなおした分
        lost = min(b.prompt, c.prompt) - c.read
        if lost < b.prompt * 0.5 and not c.after_compact:
            continue
        p = price_of(prices, c.model)
        if p is None:
            continue
        gap = (c.at - b.at).total_seconds()
        if c.after_compact:
            why = PACKED
        elif gap > b.keep:      # 切れたあとなら、モデルを替えなくても読みなおしになる
            why = "間が空いた"
        elif c.model != b.model:
            why = "途中でモデルを替えた"
        elif c.fast != b.fast:
            why = "途中で速さを替えた"
        else:
            why = "そのほか"
        fresh = c.prompt - c.read
        w = (c.plain * p["input"] + c.write_5m * p["write_5m"] + c.write_1h * p["write_1h"]) / fresh if fresh else p["read"]
        extra = max(0, lost) * (w - p["read"]) * _times(p, c) / 1_000_000
        out.append((c, why, max(0, lost), extra))
    return out


def summary(prices, calls):
    kinds, models, places = defaultdict(float), defaultdict(lambda: [0, 0.0]), defaultdict(lambda: [0, 0.0])
    unknown = defaultdict(int)
    total = 0.0
    for c in calls:
        k = cost(prices, c)
        if k is None:
            unknown[c.model] += 1
            continue
        s = sum(k.values())
        total += s
        for name, v in k.items():
            kinds[name] += v
        for box, name in ((models, c.model), (places, "サブエージェント" if c.sub else "本体の会話")):
            box[name][0] += 1
            box[name][1] += s
    prompt = sum(c.prompt for c in calls)
    why = defaultdict(lambda: [0, 0.0])
    for _, w, _, extra in misses(prices, calls):
        why[w][0] += 1
        why[w][1] += extra
    return {"calls": len(calls), "total": total, "kinds": dict(kinds), "models": dict(models), "places": dict(places),
            "unknown": dict(unknown), "hit": sum(c.read for c in calls) / prompt if prompt else 0.0,
            "misses": dict(why)}


SIZES = ((50_000, "5万まで"), (100_000, "5万〜10万"), (200_000, "10万〜20万"), (400_000, "20万〜40万"), (float("inf"), "40万より上"))


def by_size(prices, calls):
    """会話の長さごとの、1回あたりの費用。長い会話ほど、同じ一言が高くなる。"""
    box = defaultdict(list)
    for c in calls:
        k = cost(prices, c)
        if k:
            box[next(n for top, n in SIZES if c.prompt <= top)].append((sum(k.values()), k["安く読みなおす"]))
    return [(n, len(box[n]), sum(a for a, _ in box[n]) / len(box[n]), sum(b for _, b in box[n]) / len(box[n]))
            for _, n in SIZES if box[n]]
