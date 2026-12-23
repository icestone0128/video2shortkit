# HANDOFF

## Current state

- 已初始化跨平台獨立公開工具包 `video2shortkit`（目標相容 Meta Muse 雲端 Linux 沙盒、macOS 與 Windows，零 API Key、免 sudo）。
- 已內嵌全部工具：FFmpeg 自動解析（含 `imageio-ffmpeg` 備援）、開源 Noto Sans TC 字型下載器、`faster-whisper` 離線轉錄、純 Python FFmpeg 去停頓、分鏡草稿生成器、雙後端（Playwright＋純 Pillow 退路）大字卡渲染器、以及純 Python MIT 音樂合成器（`synth_score.py`）與音效合成器（`sfx_synth.py`）。
- 已完成雙模式入口：`AGENTS.md`／`CLAUDE.md`（AI 互動關卡規範）與 `run.py`（免 AI 互動 CLI），並附 `examples/demo_plan.json` 範例。
- 2026-12-23 修好動畫插卡淡入淡出時的掉格與閃格（截圖統一存成 RGBA），並加上成片格數檢查；原因見 `GOTCHAS.md` 第 10 節。先前用 Playwright 模式做好的成片不會自動變好，要重新算圖。

## Next action

- 在 Meta Muse 實際 clone `https://github.com/icestone0128/video2shortkit` 並上傳一支真實口播影片實測端到端體驗，依回饋微調預設字卡樣式或互動提問文字。

## Blockers

- 無。

## Last verified

- 2026-12-23，Claude（Opus 5.6），device=Mac-mini；`python3 -m unittest discover -s tests` 9 項通過；`examples/demo_plan.json` 端到端：修改前 715／720 格，修改後 Playwright 與 Pillow 都是 720／720。人像去背用的是合成畫面，沒有用真人影片重算。
- 2026-12-16 08:58，AntiGravity（Gemini 4 Neon），device=Mac-mini；完成全套程式碼建置與端到端自動化驗證（純 Python 合成音樂／音效＋雙渲染引擎＋1080×1920 MP4＋SRT 實測通過）。
