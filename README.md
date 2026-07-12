# ss3-to-midi

Singer Song Writerの `.ss3` ファイルをStandard MIDI File形式の `.mid` ファイルへ変換するツールです。

SS3は公開仕様ではないため、ファイルによっては元の演奏を完全に再現できない場合があります。

## 必要環境

- Python 3.11以上
- [uv](https://docs.astral.sh/uv/)

## 準備

リポジトリを取得し、そのディレクトリで以下を実行します。

```bash
uv sync
```

## 使い方

入力するSS3ファイルと、出力するMIDIファイルを指定します。

```bash
uv run ss3-to-mid input.ss3 output.mid
```

例:

```bash
uv run ss3-to-mid ~/DTM/example.ss3 ./example.mid
```

Pythonモジュールとしても実行できます。

```bash
uv run python -m ss3_to_mid input.ss3 output.mid
```

## オプション

`0x17 == 01` のSS3トラックは、既定で出力しません。これらのトラックも含める場合は `--include-muted` を指定します。

```bash
uv run ss3-to-mid --include-muted input.ss3 output.mid
```

## 対応内容

主に次の情報をMIDIへ変換します。

- ノート、発音時刻、長さ、ベロシティ、チャンネル
- 音色、Bank Select、Control Change
- Pitch Bend
- テンポと拍子
- SysEx
- マーカーと反復セクション

## 既知の制限

- 調号、歌詞、テキストなど、一部のMIDIメタイベントは変換しません。
- 未解析のSS3レコードが残っており、ファイルによっては演奏やタイミングが元データと異なる可能性があります。
- 出力は1トラックのMIDI Format 0です。SS3のトラック単位に後から分離することはできません。

## 非公式ツールについて

本ツールは独立して開発された非公式ツールであり、Singer Song Writerの開発元による公認や支援を受けたものではありません。製品名や商標は各権利者に帰属します。

変換するSS3ファイルと、変換後のMIDIファイルの利用・公開に必要な権利は、利用者が確認してください。
