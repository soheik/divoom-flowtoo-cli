[English](README.md) | **日本語**

# FlowToo CLI for Mac
Divoom FlowToo にテキストと静止画を表示し、明るさ・時計フェイス・カウントダウンを切り替える小さなCLI。Home Assistant、常駐サーバー、クラウド認証は不要です。Bluetooth Classic / RFCOMMを使います。

## はじめに
1. FlowTooを起動し、Macの「システム設定 → Bluetooth」でペアリングします。
2. `git clone https://github.com/soheik/divoom-flowtoo-cli.git` で取得し、そのフォルダをターミナルで開きます。Python 3.10以上とXcode Command Line Toolsが必要です。後者がなければ `xcode-select --install` を実行してください。
3. 下記の `AA:…` を、`./flowtoo devices` で表示された **自分のFlowTooのアドレス** に置き換えます。一覧が空ならまずMacでペアリング済みか確認してください。名前を変更した場合は元に戻すか、分かっている機器アドレスを手動で指定できます。

```sh
bash install.sh
./flowtoo devices
export FLOWTOO_MAC='AA:BB:CC:DD:EE:FF'
export PATH="$PWD:$PATH"
flowtoo brightness 30
```

ターミナルへのBluetoothアクセスを求められたら許可してください。接続エラー時は、MacでFlowTooを音声出力先にしていないことを確認し、必要ならBluetoothのオーディオ接続を解除します（ペアリングは残す）。スマホのDivoomアプリも閉じてから、再試行してください。このCLIが音声接続を自動で切ることはありません。

## コマンド
```sh
flowtoo text "Task completed"
flowtoo image success.gif
flowtoo brightness 30
flowtoo clock 848
flowtoo countdown 25:00
flowtoo status
```

- `text`：中央に折り返して描画し、**静止画1枚**として送信。日本語が表示されない場合は `--font /path/to/font.ttc` を `text` の引数として指定。
- `image`：PNG/JPEG/GIFなど。GIFは1フレーム目のみ。縦横比を保ち、黒地に収めます。送信単位は本体液晶の物理解像度ではなく、上流実装と同じ128×128です。実機での拡大・配置は未確認です。
- `brightness`：0〜100。
- `clock`：時刻を設定するのではなく、時計フェイスのIDを指定。**切り替わるのは本体に入っている時計だけ**です。本体はIDを受け取りますが（応答 `bd 2a <ID>`）、公開カタログのID（848や10など）は、アプリで本体に入れていなければ表示されません。848は上流のREADMEにある例で、実機では切り替わりませんでした。
- `countdown`：本体タイマーを分:秒で開始。25:00は25分。送信後はCLIを起動しておく必要はありません。
- `status`：DeviceId、現在の明るさ、本体の設定（24時間表示、自動オフなど）を表示。`--json` で、本体から届いたJSONをそのまま出力します。本体の情報を問い合わせる命令（`0xbd 2b 00`）を送り、本体が送ってくる報告を約0.5秒途切れるまで集めます。画面は変えません。
- `--mac` でアドレスをその場で指定、`--channel` でRFCOMMチャンネルを指定できます（既定1）。共通オプションはサブコマンドの前に置きます。

## Bluetoothなしで確認
```sh
flowtoo --dry-run --preview preview.png text "Task completed"
flowtoo --dry-run --preview preview.png image success.gif
flowtoo --dry-run clock 848
.venv/bin/python -m unittest discover -s tests -v
```

まず `brightness 30`、次に `text` の順で、実際の画面を確認すると接続と画像転送を切り分けられます。`RFCOMM write completed` は書き込み結果で、画面が変わったことまで保証しません。画像転送は本体の要求を待ってからチャンクを送ります。要求を受信できなければ打ち切ります。接続済みで待機応答だけがないと確認した場合に限り、実験用に `flowtoo --send-without-request image success.gif` を試せます。

macOS 27 / Swift 6.4のMacでビルドし、FlowToo実機で `brightness`、`text`、`image`、`countdown`、`status` の動作を確認しました（2026-12-13）。`clock` は上記のとおり、本体に入っている時計にしか効きません。書き換えるのは表示や設定のみで、カスタムページやファームウェアには触れません。

## 参照資料
- [hass-divoom](https://github.com/d03n3rfr1tz3/hass-divoom/tree/7582d4fe56f75fe47834e063e7214a0b1ffcbff1) のFlowToo専用実装とテスト。RGB565ビッグエンディアン、Zstandard window log 16、転送の要求と再送、明るさ・時計・タイマーのコマンドを参照。上流のMITライセンスを同梱。
- [divoom-minitoo-osx](https://github.com/alvinunreal/divoom-minitoo-osx/tree/09143f565d091948317f90f0d60cabb51b86c2c4) のmacOS RFCOMM接続方法と公開のプロトコル調査。MiniToo用のRGB888メディア形式は使っていません。
- [Apple: IOBluetoothRFCOMMChannel](https://developer.apple.com/documentation/iobluetooth/iobluetoothrfcommchannel)。

## 免責
Divoomとは無関係の非公式ツールです。「Divoom」「FlowToo」はDivoomの商標です。プロトコルは公開されている実装と実機の挙動から相互運用のために調べたもので、動作は保証しません。使用は自己責任でお願いします。

## ライセンス
MIT（`LICENSE`）。hass-divoom 由来の部分は、同梱の `LICENSE-hass-divoom.txt`（MIT）に従います。
