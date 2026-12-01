# 開発者向けドキュメント

## 構成

- `run.bat`: Windows でダブルクリック起動するためのファイル
- `main.py`: Tkinter の画面、操作、変換処理のスレッドと画面更新
- `video_speed_adjuster.py`: FFmpeg の検出、動画情報の取得、コマンド生成、変換と停止処理
- `tests/test_video_speed_adjuster.py`: 出力名と FFmpeg コマンドなどのテスト

画面から変換処理を呼び出し、進捗はキューを通じて画面に反映します。変換結果は一時ファイルに出力し、成功後に確定します。

## テスト

```powershell
python -m unittest discover -s tests -v
```

テストは標準ライブラリのみで実行できます。画面操作や実際の動画変換は別途確認してください。起動時のエラーは `python main.py` をターミナルから実行して確認できます。
