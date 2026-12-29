# ai-cost-meter

> SOLUTION #009 / 記事: https://note.com/angai_lab/n/nb32ec7b46d0c

Claude Code が手元に残している記録から、**何に費用がかかったか**と、**仕事が1件終わるまでにいくらかかったか**を数えるツールです。

- 読むだけです。記録を変えません。通信しません。AI も呼びません
- 会話の文は出しません。出すのは、数とモデル名と、会話の番号の先頭8文字だけです(`--jobs` を使うと、控えに書いた仕事の名前も出ます)
- ほかの部品は要りません(Python 3.11 以上。入れるときだけ、ネットにつなぎます)

## 入れる

```sh
git clone https://github.com/angai-lab/009-ai-cost-meter.git
cd 009-ai-cost-meter
python3 -m venv .venv
.venv/bin/pip install -e .
```

## 見本で試す

```sh
.venv/bin/ai-cost-meter sample-data/logs --jobs sample-data/jobs.csv
```

最後のほうに、こう出ます。

```text
[完了1件あたり(やり直しと中断も入れて割る)]
  見積: 3 件中 2 件完了 / 4 回試した / 合計 $2.00 / 1件 $1.00
```

## 自分の記録を数える

```sh
.venv/bin/ai-cost-meter ~/.claude/projects --from 2026-12-01 --sessions
```

記録が多いと、1〜2分かかります。

- `--from` `--to` — 期間(`--to` の日は含みません)
- `--sessions` — 会話ごとの一覧(費用の高い順に10)
- `--jobs jobs.csv` — 仕事の控えと合わせて、完了1件あたりを出す
- `--if-model claude-sonnet-5-6` — 同じ量を、別のモデルの値段で数えなおす(使う量はモデルで変わるので、目安です)
- `--prices 自分の表.toml` — 値段の表を差し替える

どこを直すかは、`skill/ai-cost-meter/SKILL.md` の「進め方」に沿って、1つだけ選びます。Claude Code に頼むなら、「SKILL.md のとおりに、直す所を1つ選んで」と言います。

## 仕事の控え(jobs.csv)

```csv
仕事,種類,開始,終了,結果,会話
見積A,見積,2026-12-01 09:00,2026-12-01 10:00,やり直し,
見積A,見積,2026-12-01 11:00,2026-12-01 12:00,完了,
```

「結果」は 完了・やり直し・中断 のどれか。同じ時間に2つの仕事をしたときは、「会話」に会話の番号の先頭を書いて分けます。くり返す仕事は「週次集計 12-01」のように、名前に日付を付けます。

記録の無い時間がある仕事は、1件あたりに入れません。ターミナルで使った Claude Code の記録は、ふつう30日で消えます(デスクトップアプリの会話は、ふつう残ります)。出した結果は保存しておいてください。

## 知っておくこと

- **定額プランの請求額ではありません。** 使った量を定価に直した、比べるための数字です
- 値段は 2026-12-29 に[公式の表](https://platform.claude.com/docs/en/about-claude/pricing)で確かめました。`src/ai_cost_meter/prices.toml` を直せます
- 圧縮の要約づくりなど、裏で送られる問い合わせは、記録に見当たらず、合計に入っていません
- 数えるのは Claude Code の記録だけです。ほかの AI や、claude.ai の画面での会話は入りません
- いまの会話の様子や残りの枠は、Claude Code の `/usage` で見られます。このツールは、期間をまたいだ比べと、仕事1件あたりを見るためのものです
- 試したのは macOS と、Python 3.12・3.15 です。Windows では試していません

## 中身

`docs/spec.md`(決まり) / `docs/test-report.md`(確かめたこと) / `skill/ai-cost-meter/`(Claude Code に手伝わせる手順と、引き継ぎの1枚)

MIT License
