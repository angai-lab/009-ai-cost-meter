# ai-cost-meter — Claude Code への案内

Claude Code が手元に残す記録(`~/.claude/projects/` の `.jsonl`)から、数だけを取り出し、定価での費用・余計に読みなおした額・完了1件あたりの費用を出すローカルのツール。入口は `.venv/bin/ai-cost-meter`(`src/ai_cost_meter/cli.py`)。

- ふるまいの正本は `docs/spec.md`。使う手伝いをするときは `skill/ai-cost-meter/SKILL.md` に従う。
- 変更したら `.venv/bin/python -m pytest -q` を通す。実行していないテストを「通った」と書かない。
- 守ること:
  - **会話の文を、読み上げない・書き出さない。** 取り出すのは、時刻・モデル名・トークンの数・会話の番号だけ。
  - 記録に書きこまない。消さない。通信しない。
  - 出した額を「請求額」と呼ばない。定価に直した、比べるための数字。
  - 値段を `src/` のコードに書かない。`prices.toml` に、出典と確認日を付けて置く。
  - 完了1件あたりから、やり直しと中断の費用を外さない。
- 見本の正解(`truth.json`)は `tools/make_samples.py` の表から計算する。ツールの結果から作らない。データは架空のみ。
- 依存は無し(テストだけ pytest)。
