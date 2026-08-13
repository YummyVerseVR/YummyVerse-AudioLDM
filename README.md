# YummyVerse-AudioLDM

FastAPIで動作するAudioLDMオーディオ生成サーバです。
`settings/config.json`に定義したモデル設定・チェックポイント・出力先を使い、バックグラウンドで音声生成を実行します。

## 主要機能
- POST `/generate` で音声生成タスクを受付
- GET `/status/{task_id}` でタスク状態確認
- GET `/queue` で現在のタスクキュー確認
- GET `/ping` でヘルスチェック
- 生成結果を `output/` に保存し、期限切れ後に自動削除
- `control` / `logger` エンドポイントを経由した外部連携

## 必要環境
- Python 3.10 以上
- Poetry（推奨）
- 依存パッケージは `pyproject.toml` で管理
- `data/checkpoints/` にモデルチェックポイントを配置

## インストール
```bash
cd YummyVerse-AudioLDM
pip install poetry
poetry install
```

## 起動方法
```bash
uv sync
uv run src/entry.py
```

オプションを指定する例:
```bash
uv run src/entry.py --port 8001 --config settings/config.json --debug --logging
```

## コマンドライン引数
- `--port / -p` : サーバのポート番号
  - デフォルト: 8001
- `--config / -c` : 設定ファイルのパス
  - デフォルト: `settings/config.json`
- `--debug / -d` : デバッグモードを有効化
  - デバッグ時は一部ネットワーク連携がスキップされます
- `--logging / -l` : ロギングを有効化
  - `pylognet` 経由でログサーバに送信します

## 設定ファイル `settings/config.json`
```json
{
  "config": "./config/kaggle_custom.yaml",
  "checkpoint": "./data/checkpoints/trained.ckpt",
  "output": "./output",
  "expire": 300,
  "endpoints": {
    "control": "http://10.0.1.11:8000",
    "logger": "http://10.0.1.11:9000"
  },
  "system": {
    "enable_logging": false,
    "debug_mode": false,
    "port": 8001
  }
}
```

### 主な設定項目
- `config` : AudioLDMモデルの YAML 設定ファイルパス
- `checkpoint` : モデルチェックポイントのパス
- `output` : 生成音声の出力ディレクトリ
- `expire` : 生成音声ファイルの有効期限（秒）
- `endpoints.control` : 結果保存用コントロールサーバの URL
- `endpoints.logger` : ロギングサーバの URL
- `system.enable_logging` : ロギングの有効/無効
- `system.debug_mode` : デバッグモードの有効/無効
- `system.port` : 設定ファイル内のデフォルトポート

## API 仕様
### POST /generate
リクエスト例:
```json
{
  "user_id": "task123",
  "prompt": "雨の庭園で鳥がさえずる音"
}
```

レスポンス:
- `202 Accepted`
- `task_id` を返却

### GET /status/{task_id}
タスクの状態を確認します。

### GET /queue
現在のタスクキューを返します。

### GET /ping
ヘルスチェック用。`pong` を返します。

## Docker / Compose
`compose.yml` では `settings/config.json` をコンテナにマウントします。

## 注意事項
- デバッグモードでは外部 DB 連携がスキップされます。
- `control` エンドポイントが設定されている場合、生成完了後に音声ファイルを送信して保存します。
- 生成完了後のファイルは `expire` で指定した期間を過ぎると削除されます。

## One-shot Worker Adapter

`src/worker_cli.py` は、大学側Workerから1件のAudioLDM生成を実行するためのCLI境界です。モデルのロードと生成は既存の`AudioLDMController`が担当し、このadapterは引数検証、16 kHz PCM WAVの検証、atomicな成果物公開、SHA-256付きmanifest生成を担当します。

```bash
uv run python src/worker_cli.py \
  --prompt "Sound of eating crispy food" \
  --output /job/sound.wav \
  --config settings/config.json \
  --manifest /job/manifest.json
```

Hermetic testはcheckpointやCUDAを必要とせず、次の軽量環境だけで実行できます。

```bash
PYTHONPATH=src uv run --no-project --with pytest --with pyyaml \
  pytest -q src/tests/test_worker_cli.py
```
