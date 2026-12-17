# lecture-video

## ツール概要

PowerPointやPDFのスライドに、VOICEVOXで読み上げた音声を付けて1本のMP4を作ります。
PowerPointなら、各スライドの発表者ノートに原稿を書くだけで動画にできます。
PDFにはMarkdownまたは別のPowerPointの発表者ノートを組み合わせます。

## セットアップ

### Git + Poetry でスクリプトを実行する

```powershell
git clone https://github.com/amano41/lecture-video.git
cd lecture-video
poetry install --no-root
poetry run python src/make_videos.py --help
```

### pipx + Git でコマンドをインストールする

```powershell
pipx install --python 3.14 "git+https://github.com/amano41/lecture-video.git"
lecture-video --help
```

### pipx + ローカルフォルダーからインストールする

```powershell
pipx install --python 3.14 .
lecture-video --help
```

## 実行コマンド

pipxの場合は資料のあるフォルダーで実行します。
Poetryの場合は、以下の `lecture-video` を `poetry run python src/make_videos.py` に置き換え、リポジトリのルートから資料のパスを指定してください。

```powershell
# PowerPointの発表者ノートを読み上げる
lecture-video "第2部.pptx"

# PDFの各ページにMarkdown原稿を付ける
lecture-video --source "配布版.pdf" --script "原稿.md"

# 設定ファイルを使う（書き方は「カスタマイズ」参照）
lecture-video "第2部.pptx" --config "授業用.json"

# 話速とフレームレートを個別に指定する
lecture-video "第2部.pptx" --speed-scale 1.1 --fps 30
```

- **保存先**　既定は実行フォルダーの `build/<映像ソース名>.mp4` です。`--out "配布用/第2回.mp4"` でファイル名を指定できます。ディレクトリを指定すると、その中にソースと同名のMP4を保存します。新しいディレクトリは `--out "配布用/"` のように末尾に `/` を付けます。同名の出力ファイルは上書きします。
- **原稿の事前確認**　上記の入力に `--check` を加えると、ページと原稿の対応を表示して終了します。動画は生成せず、VOICEVOXとFFmpegの起動も不要です。

## 読み上げ原稿

PowerPointでは各スライドの発表者ノートに本文を書きます。別のPowerPointを `--script` に指定した場合もページ順に対応します。どの形式でも、映像の全ページに1ページ分ずつ本文を用意してください。

MarkdownはUTF-8で保存します。1行が1つの読み上げ単位で、普通の文章も箇条書きも使えます。

```markdown
## スライド16
- まず、横軸に注目してください。
- 横軸は経過時間を表します。

## スライド17
次に、二つの結果を比較します。
```

1つの原稿では、次のいずれかの形式にそろえてページを区切ります。

| 区切り方 | 書き方とページの対応 |
| --- | --- |
| 番号見出し | `## スライド16`、`## Slide 16`、`## 16`。開始番号は任意で、映像の先頭ページから連番で対応します。 |
| タイトル見出し | `## 実験の目的`。PowerPointのタイトル、またはPDFページの先頭の空でないテキスト行と照合します。各ページに固有のタイトルがあれば、原稿の順番は自由です。 |
| 水平線 | 見出しを省き、ページの境目に単独行の `---` を置くと、映像のページ順に対応します。見出しを使う原稿で `---` の直後に `##` 見出しを書くと、合わせて1つの区切りになります。 |

## カスタマイズ

`--config` に渡すJSONには、変更したい項目だけを書きます。たとえば次の内容を `授業用.json` として保存すると、全体を30 fpsにし、スライド16だけ話速を0.95倍にできます。コマンドで明示した個別引数は、スライド別設定を含むJSONの設定より優先します。

```json
{
  "video": { "fps": 30 },
  "slides": { "16": { "speed_scale": 0.95 } }
}
```

表の `voice.speed_scale` は、JSONの `voice` の中に `speed_scale` を書くことを表します。

| 設定 | 引数 | 説明 | 既定値 |
| --- | --- | --- | --- |
| `voice.engine_url` | `--engine-url` | VOICEVOX ENGINEの接続先 | `http://127.0.0.1:50021` |
| `voice.speaker_id` | `--speaker-id` | 話者のスタイルID。エンジンの `/speakers` で確認できます | `3` |
| `voice.speed_scale` | `--speed-scale` | 話速の倍率 | `1.0` |
| `voice.pitch_scale` | `--pitch-scale` | 声の高さの調整量 | `0.0` |
| `voice.intonation_scale` | `--intonation-scale` | 抑揚の強さ | `1.0` |
| `voice.volume_scale` | `--volume-scale` | 音量の倍率 | `1.0` |
| `voice.pause_length_scale` | `--pause-length-scale` | 句読点など、文中の「間の長さ」の倍率 | `1.0` |
| `audio.sample_rate` | `--sample-rate` | 音声のサンプリングレート（Hz） | `24000` |
| `audio.pre_silence_s` | `--pre-silence-s` | 各行の音声に含める開始無音（秒） | `0.1` |
| `audio.post_silence_s` | `--post-silence-s` | 各行の音声に含める終了無音（秒） | `0.1` |
| `audio.slide_start_pause_ms` | `--slide-start-pause-ms` | スライド表示後、最初の行の前に足す無音（ミリ秒） | `600` |
| `audio.sentence_pause_ms` | `--sentence-pause-ms` | 同じスライドの行と行の間に足す無音（ミリ秒） | `300` |
| `audio.slide_end_pause_ms` | `--slide-end-pause-ms` | 最後の行の後、スライド末尾に足す無音（ミリ秒） | `600` |
| `video.width` | `--width` | 動画の幅（ピクセル、正の偶数） | `null`（自動） |
| `video.height` | `--height` | 動画の高さ（ピクセル、正の偶数） | `null`（自動） |
| `video.fps` | `--fps` | フレームレート（フレーム/秒） | `24` |
| `video.padding_color` | `--padding-color` | 縦横比を保って表示したときの余白の色 | `"#FFFFFF"`（白） |
| `slides` | — | スライド別に声や無音を設定。キーは番号見出しの番号、それ以外は1から始まるページ番号 | `{}` |

幅と高さがともに自動なら、先頭ページの寸法を144 dpiで換算します。片方だけ指定すると縦横比からもう片方を計算し、両方を指定すると各ページを指定枠に収めます。

動画の公開・配布時は、使用したVOICEVOX音声の利用規約とクレジット表記条件を確認してください。
