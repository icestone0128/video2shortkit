# video2shortkit

把一支口播影片，**完全離線、免 API Key、跨平台（Meta Muse / Linux / macOS / Windows）**製作成高質感 `1080×1920` 直式手機短片（MP4＋SRT）。

## 特色

- **最簡易離線轉錄**：內建 `faster-whisper`（預設 `small` CPU `int8`，自動簡轉繁），不需要任何雲端 API Key。
- **100% 純 Python 音樂與音效**：內嵌純 Python 背景音樂合成器（`synth_score.py`：輕快撥弦 / 溫暖 / 明亮 / 平靜，說話時自動壓低音量）與 UI 音效合成器（`sfx_synth.py`：`chime`、`blip`、`pop`），零外部音檔資料庫依賴、零版權問題。
- **大字體動態概念圖解小卡＋景別跳剪**：自動切分短拍字幕、1.24x 特寫跳剪與大字級概念圖解小卡（專為手機小螢幕優化，清楚易讀），支援 Playwright HTML/SVG 高質感渲染，並在無瀏覽器系統庫的沙盒環境自動降級為純 Python Pillow 渲染。
- **跨平台免 sudo 安裝**：透過 `imageio-ffmpeg` 自動提供靜態 FFmpeg、自動下載開源繁體中文字型（Noto Sans TC, SIL OFL 1.1），在 **Meta Muse 雲端沙盒**、Linux、macOS 與 Windows 皆可直接執行。
- **雙模式使用**：
  1. **AI 協作模式**：把本 repo 交給 **Meta Muse / Claude / Codex / AntiGravity**，AI 讀完 `AGENTS.md` 會自動幫你安裝、轉錄、設計概念圖解分鏡，並在關鍵節點停下來問你意見。
  2. **免 AI 互動模式**：完全不用 AI，直接跑 `python3 run.py your_video.mp4`，照終端機提問一步步確認分鏡、配樂與音效就能出片。

---

## 快速開始（Quick Start）

### 1. 一鍵安裝（Linux / Meta Muse / macOS / Windows）

```bash
git clone https://github.com/icestone0128/video2shortkit.git
cd video2shortkit
python3 setup.py
```

> 若你在 Meta Muse 或容器環境想直接安裝到現有 Python，改跑：
> `python3 setup.py --use-current-python`

### 2. 模式 A：免 AI 直接在終端機互動產片

```bash
# macOS / Linux
.venv/bin/python run.py path/to/your_video.mp4

# Windows
.venv\Scripts\python.exe run.py path\to\your_video.mp4
```

互動流程會依序向你確認：
1. **分鏡與概念小卡是否可行**（可直接套用，或編輯 `work/<name>/storyboard_plan.json` 後繼續）
2. **是否需要背景音樂**（以及曲風：`playful` / `warm` / `bright` / `calm`）
3. **是否需要轉場與重點叮聲音效**（以及音量：清晰 `-16 LUFS` / 柔和 `-20 LUFS`）
4. **公開發布或私人自用**（自動切換社群安全區或大字卡舒適構圖）
5. **4 格預覽圖確認** → 開始算成 `1080×1920` MP4（−14 LUFS）＋ 同步 SRT！

### 3. 模式 B：交給 Meta Muse 或任何 AI Agent 幫你做

直接對你的 AI 說：

> 「請讀取這個 repo 的 `AGENTS.md` 與 `examples/demo_plan.json`，幫我把 `<你的影片路徑>` 做成一支手機短片。」

AI 會自動檢查環境、跑去停頓與 Faster-Whisper 轉錄、依你的口播內容幫你設計精彩的 6–8 張概念圖解小卡，並依 `AGENTS.md` 停下來向你確認分鏡、音樂、音效與預覽圖後再出片。

---

## 內嵌工具一覽

| 模組 | 檔案 | 說明 |
| :-- | :-- | :-- |
| 環境安裝與檢查 | `setup.py` | 跨平台建立環境、安裝套件、驗證 FFmpeg、下載 Noto Sans TC |
| 免 AI 互動入口 | `run.py` | 全程互動式 CLI，從原片一路產出 MP4＋SRT |
| 智慧去停頓 | `scripts/smart_cut.py` | 純 Python ＋ FFmpeg `silencedetect` 剪除長空白 |
| 離線轉錄 | `scripts/transcribe.py` | `faster-whisper` 逐字時間碼＋自動簡轉繁 |
| 分鏡草稿產生 | `scripts/plan_builder.py` | 自動切短拍字幕、景別交替與小卡骨架 |
| 影片合成渲染 | `scripts/render_short.py` | 1080×1920 景別跳剪＋雙渲染後端（Playwright / Pillow）＋壓低混音＋-14 LUFS |
| 純 Python 配樂 | `scripts/audio/synth_score.py` | 4 種情緒離線和弦撥弦配樂合成（MIT） |
| 純 Python 音效 | `scripts/audio/sfx_synth.py` | `chime`/`blip`/`pop`/`whoosh`/`impact` 離線音效合成（MIT） |

## 授權

MIT License（詳見 [LICENSE](LICENSE)）。內建自動下載之 Noto Sans TC 字型採 SIL Open Font License 1.1。
