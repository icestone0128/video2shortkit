# AGENTS.md — video2shortkit

本 repo 是一個**完全離線、零 API Key、跨平台（Meta Muse Linux 沙盒 / macOS / Windows）**的影片轉手機短片工具包。任何 AI Agent（Muse、Claude、Codex、AntiGravity）讀取本檔後，請嚴格遵守以下流程與互動關卡。

## 核心原則

- **零外部 API / 零私有資料庫**：轉錄一律用本機 `faster-whisper`；配樂與音效一律用本 repo 內嵌的純 Python 合成器（`scripts/audio/synth_score.py`、`scripts/audio/sfx_synth.py`）；FFmpeg 優先用系統版，無系統版時自動使用 `imageio-ffmpeg` 內建靜態版（免 sudo）。
- **字卡必須夠大、標題／橫條防爆框、且僅在有版面需求片段用「影片縮小＋外圍霧化」**：`templates/overlay.html` 與 Pillow 退路皆採放大字卡設計（主標題 48–50px、膠囊與副標 28–32px、SVG 圖示 152px），封面大標題與滿版滑動橫條依字數自動縮放絕不超出外框或跑出螢幕；若特定段落需要放大型標題或密集圖卡、原片人臉佔版面太大會被擋住時，請**只針對該鏡頭**在 `shots[]` 加上 **`"blur_inset": true`**（搭配 `"inset_scale": 0.78`），將該段原片縮到適當大小並於外圍做柔邊霧化背景（**非整支從頭縮到尾**），一般口播段仍維持滿版，嚴禁遮擋人臉。
- **真人＋全螢幕程式動畫插卡（無外框去背人像 PiP）與五大快剪特效**：
  - 全螢幕動畫（`cutaways`）：講到核心觀念的 2.5–4 秒切進 `1080×1920` 30fps 逐格動畫（`flow`／`compare`／`mindmap`／`bars`，附點陣底紋、螢光筆刷過、流動虛線與進度條），同時用本機 MediaPipe 多類別人像分割（`scripts/person_cutout.py`，`selfie_multiclass_256x256.tflite`，針對原始未霧化影片獨立區分頭髮與背景避免頭部缺角）把講者**去背成無外框人像**放進右下角（照風格 A／B 做法，不額外加方框），轉場完全不突兀。
  - 五大節奏特效（一支片合計點綴 2–4 次，不每句亂加）：① **第 0 格吸睛大標題封面（`cover_title`）**、② **滿版大字橫條（`banners`，2.5 倍大字由右往左滑過＋暫收字幕＋`whoosh`）**、③ **放射狀速度線（`speedlines`，開場或高潮 1 秒＋`whoosh`）**、④ **比喻小貼紙彈出（`stickers`：`confused|silence|zongzi|lightbulb|warning|target`＋`pop`）**、⑤ **關鍵轉折「配樂抽空留白」（`bgm_drops`，抽空 0.35–0.5 秒再回來）**。
  - Playwright 與純 Python Pillow 退路皆完整支援，Meta Muse 沙盒免 sudo 100% 可跑。
- **渲染器自動降級**：預設 `--renderer auto`，環境有 Playwright Chromium 時使用 HTML/SVG 高質感模式；在無法安裝瀏覽器系統庫的沙盒（如部分雲端 Linux 容器）自動切換純 Python Pillow 渲染，確保 100% 可出片。

## 標準執行流程（含必問互動關卡）

1. **環境確認與自動安裝**：
   - 先跑 `python3 setup.py --check`。若缺套件或字型，執行 `python3 setup.py`（在 Muse 或無 venv 需求環境可加 `--use-current-python`）。
2. **去停頓與離線轉錄**：
   - 執行 `scripts/smart_cut.py <原片> --out work/<任務名>/cut.mp4` 去除中間空白停頓（預設開頭保留 `--head-pad 0.30` 秒、結尾保留 `--tail-pad 0.60` 秒自然留白，避免一開口或收尾太突兀）。
   - 執行 `scripts/transcribe.py work/<任務名>/cut.mp4 --out-json work/<任務名>/transcript.json --out-srt work/<任務名>/transcript_raw.srt --model small`。
3. **設計分鏡、概念圖解小卡與全螢幕程式動畫插卡（參考 `examples/demo_plan.json`）**：
   - 讀完 `transcript.json`，替使用者設計 5–8 張連續動態概念圖解小卡（`cards`）、**2–3 段全螢幕程式動畫插卡（`cutaways`，每段 2.5–4 秒，選用 `flow`／`compare`／`mindmap`／`bars`）**，與短拍字幕（每拍建議 5–8 字，重點句標 `emphasis: true`），校正明顯聽寫錯字，存為 `work/<任務名>/storyboard_plan.json`。
   - **圖卡與動畫插卡時序**：不要讓新圖卡只出現不到 1 秒就被全螢幕動畫蓋掉、動畫後又切回同一張。正確做法是前一張圖卡延續到動畫開始（`prev_card.end = cutaway.start`），新圖卡在動畫結束後才切入（`card.start = cutaway.end`），`chips[].at` 也要落在圖卡實際可見期間。
   - **封面／橫條位置**：人物頭部偏高時，可在 plan 用 `cover_title.y`、`banners[].y` 把大標題／橫條移到下巴以下，避免預設位置碰到額頭或下半臉。
4. **互動關卡（動手算圖前，必須先停下來問使用者這 4 件事）**：
   - **分鏡、概念小卡與全螢幕動畫插卡是否可行**：列出預計片長、切角、每張小卡標題，以及哪幾秒會切進全螢幕程式動畫（與選用的動畫類型），確認是否要調整。
   - **是否需要背景音樂**：若需要，請使用者選情緒（`playful` 輕快撥弦 / `warm` 溫暖 / `bright` 明亮 / `calm` 平靜）。
   - **是否需要音效**：若需要，確認音量（預設 `-16 LUFS` 清晰叮聲，或 `-20 LUFS` 柔和）。
   - **是否公開發布**：公開發佈（`publish_mode: "public"`）套用社群平台安全區；不發佈（`publish_mode: "private"`）採較低字幕（`y=1320`）與較高卡片（`top=108`），完全避開臉與頭頂。
5. **預覽確認關卡（必做防遮臉檢查）**：
   - 執行 `scripts/render_short.py work/<任務名>/cut.mp4 --plan work/<任務名>/storyboard_plan.json --out output/<任務名>.mp4 --preview --preview-out work/<任務名>/preview_sheet.png`。
   - **AI 必先自檢 4 格預覽圖與開頭音軌**：確認「上方字卡未壓到頭頂、下方字幕未擋住下巴或人臉、封面大標題與橫條未超出外框、去背人像 PiP 頭頂完整無缺角」；若有遮擋，調整 `layout.card_top`、`layout.caption_y` 或於該鏡頭啟用 `shots[].blur_inset: true` 重產預覽；若從中段裁切開頭夾進前句殘音，量測開頭音軌靜音氣口並設定 `head_mute` 消音（詳見 `GOTCHAS.md`），確認無誤後才算整支成片。
6. **正式算圖與交付**：
   - 執行 `scripts/render_short.py work/<任務名>/cut.mp4 --plan work/<任務名>/storyboard_plan.json --out output/<任務名>.mp4`。
   - 確認輸出 `output/<任務名>.mp4`（1080×1920 H.264 `yuv420p`、AAC 雙聲道、約 -14 LUFS）與同步字幕 `output/<任務名>.srt` 皆存在且無報錯後交付。出現 `[error] … frames are missing` 代表成片掉格，不可交付（原因見 `GOTCHAS.md` 第 10 節）。

## 專案目錄說明

- `setup.py`：跨平台一鍵安裝與環境檢查
- `run.py`：免 AI 人類互動式 CLI 主入口
- `scripts/`：轉錄、去停頓、分鏡草稿、渲染引擎與純 Python 音樂／音效合成器（`scripts/audio/`）
- `templates/`：HTML/SVG 動態疊層模板與預設主題色票
- `STYLE.md`：完整 28 色預設配色、字幕形式、字卡喜好、聲音強度關係與 AI 客製化改色指南（使用者想改成自己風格時必讀）
- `GOTCHAS.md`：實戰踩坑與避雷清單（防爆框字級、逐鏡頭 `blur_inset`、多類別去背防頭頂缺角、開頭 20ms 能量量測＋`head_mute` 消殘音、動畫快取與響度基準，算圖前必讀）
- `examples/`：完整分鏡與概念圖解 JSON 範例
- `work/`：工作暫存（不進 Git）
- `output/`：最終成品 MP4 與 SRT（不進 Git）
