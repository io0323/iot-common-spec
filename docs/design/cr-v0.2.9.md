# 共通仕様 v0.2.9 変更案（作品04 から）

Dec 17, 2026 · @io

作品04（app-01）の開発と結合テスト v1.0.0 で見つかった、共通仕様 v0.2.8 の空白5件を、3つの変更案（CR）にまとめる。

## まとめ

5件を CR-1〜3 にまとめる。中身の変わる変更は CR-2 だけで、CR-1 は作品03・04 がいま出している形を仕様に写すだけ、CR-3 はキットに選択肢を足すだけ。推奨どおりなら、作品01・02 のコードは変わらない。

| CR | 作品04 の OQ | 内容 | 推奨 | コードを直す作品 | 共通仕様の番号（案） |
| --- | --- | --- | --- | --- | --- |
| CR-1 | OQ-4・OQ-11・OQ-25 | CLOCK\_SKEW・DATA\_DROPPED・DEVICE\_OFFLINE/ONLINE の detail を定め、Schema で検査する | A：作品03・04 の今の形を必須項目として定める | なし（作品04 は表示を強めるだけ） | #66 |
| CR-2 | OQ-12 | request/ack の done に limited・applied を足す | A：任意項目として足し、作品03 が cmd/ack から写す | 作品03・作品04 | #67 |
| CR-3 | OQ-9 | iotspec-sim の開始時刻を上書きする `--start` | A：`--start now｜<時刻>` を足す。既定は今のまま | 作品04（`sim.live` を消す）・結合テスト | #68 |

確かめたもの：共通仕様 v0.2.8（`docs/spec.md` 第6章・`schemas/event.schema.json`・`request_ack.schema.json`・`cmd_ack.schema.json`・`src/iotspec/sim/cli.py`）、作品03 v0.9.6（`src/core/Core.cpp`・`command/RequestHandler.cpp`・`CommandManager.h`）、作品04 v0.9.0（`services/data_dropped.py`・`sim/live.py`）。

## CR-1 event の detail を定める（OQ-4・OQ-11・OQ-25）

第6章は、この3つのコードの detail を定めていない（DATA\_DROPPED は「件数を detail に」とだけ）。受け手の作品04 は「どの機器が」を画面や通知の重複判定に使いたいが、仕様にない項目には頼れない。出す側は、すでに下の形でそろっている。

| コード | 出す作品 | いまの detail（実装） | 案 |
| --- | --- | --- | --- |
| CLOCK\_SKEW | 03 | `{device_id, ts}`。ts は受け取った電文の元の ts（文字列）。同じ機器について間隔を空けて出す | `{device_id, ts}` を必須。device\_id はズレた電文の発信元、ts はその元の ts。同じ機器について間隔を空けてよいと書く |
| DATA\_DROPPED | 03、04 | 03 は `{source: "history", count}`、04 は `{source: "db_writer", count}`。count は前回の通知から捨てた件数 | `{source, count}` を必須。source は空でない文字列（値は列挙しない。例を書く）、count は1以上の整数で「前回の DATA\_DROPPED から捨てた件数」 |
| DEVICE\_OFFLINE・DEVICE\_ONLINE | 03 | `{device_id}`（切れた・戻った機器） | `{device_id}` を必須 |

### 選択肢

- **A：今の形を必須項目として定め、Schema の if の分岐で検査する**（推奨）。出す側は既に従っているので、作品03・04 のコードは変わらない。契約テストの schema チェックで守られる
- B：項目を書くが任意にする。受け手は無い場合をいつまでも扱うことになり、定める意味が薄い
- C：定めない。作品04 は生の JSON の表示のまま

### 変えるもの

- `docs/spec.md` 第6章の表と、「detail の形」の段落
- `schemas/event.schema.json`：BOOT・RULE\_FIRED・SYSTEM\_MODE\_CHANGED と同じ形で、3つの if の分岐（DEVICE\_OFFLINE と DEVICE\_ONLINE は1つにまとめる）
- Schema の正例・負例のテスト。シミュレータの gw\_01\_lite がこのコードを出すなら、同じ形にする
- 作品04 v0.9.1：画面と通知で detail を使う（CLOCK\_SKEW は「どの機器がどれだけずれたか」を出す。DEVICE\_OFFLINE の重複判定は仕様の項目になる）

## CR-2 request/ack の done に limited・applied（OQ-12）

cmd/ack には `limited`（真偽値）と `applied`（object）があるが、request/ack にはない。そのため作品04 には、要求が安全制約で丸められたことが分からず、「安全制約により {applied} で実行」を出せない（作品04 基本設計の第0章で求めている表示）。作品03 v0.9.6 は cmd の記録に `limited` を持っているが、`applied` は持たず、request/ack にも写していない。

### 選択肢

- **A：request/ack の done に任意項目 `limited`・`applied` を足し、作品03 がその指令の cmd/ack（done）からそのまま写す**（推奨）。cmd/ack に無ければ付けない。指令を伴わない done（EMERGENCY 解除の承認）にも付けない。受け手は「無ければ分からない」と扱い、旧い作品03 とも互換
- B：作品04 が cmd/ack を購読し、request/ack の cmd\_id で結びつける。仕様の変更は要らないが、作品04 の窓口を request に限るという役割分担が崩れる
- C：足さない。作品04 は telemetry の出力（level・owner）を並べるだけのまま

### 変えるもの（A の場合）

- `docs/spec.md` 第3章（request/ack の項目）と第4章（リース「安全制約が常に優先」の段落）
- `schemas/request_ack.schema.json`：`limited`（boolean）・`applied`（object）を足し、status が done 以外のときは付けない（if の分岐）
- 契約テスト：gw-01 の役に `request_ack_limited`（cmd/ack が limited なら、対応する request/ack の done に同じ limited・applied）を足す。シミュレータの gw\_01\_lite も同じにする
- 作品03 v0.9.7：cmd の記録に applied を持たせ、request/ack の done に写す（再起動をまたいで復元する要求は、履歴にあれば写す。無ければ付けない）
- 作品04 v0.9.1：「安全制約により {applied} で実行」の表示（作品04 詳細設計 第6章。失敗扱いにしない）
- 結合テスト：S5 の pump の limited と S6 の高温インターロックで、request/ack にも limited・applied が載ることを確かめる

## CR-3 iotspec-sim の開始時刻（OQ-9）

シナリオの `start` は固定の日時で、`iotspec-sim run` には上書きする指定がない（`--speed`・`--broker`・`--duration-s`・`--uart`・`--dump` のみ）。そのまま等速で流すと、受け手（作品03・04）は全電文を時刻ずれと判定する。作品04 は `envmgr.sim.live` で、結合テストは自前の差し替えで、それぞれ start を現在時刻に替えている。

### 選択肢

- **A：`iotspec-sim run --start now｜<ISO 8601 の時刻>` を足す**（推奨）。指定しなければ今のままシナリオの start（`--dump` の出力を再現できる）。`now` は起動時の現在時刻（UTC、ミリ秒）。等速以外で流すと、仮想時刻は現在時刻から離れていくことを書く
- B：環境変数（`IOTSPEC_SIM_START`）で指定する。コマンドの説明に現れず、見落としやすい
- C：等速のときは既定を現在時刻にする。既存の使い方（固定の時刻での再現）が変わる

### 変えるもの（A の場合）

- `src/iotspec/sim/cli.py` と `docs/` のシミュレータの説明、テスト（`now`・時刻の指定・不正な値）
- 作品04 v0.9.1：`envmgr.sim.live` を消し、デモと MQTT 結合テストで `--start now` を使う
- 結合テスト：開始時刻の差し替えをやめ、`--start now` を使う

## 進め方

仕様を先に決め、そのあと各作品を追随させ、最後に結合テスト v1.1.0 でまとめて確かめる。

1. **iot-common-spec v0.2.9**：CR-1〜3 を open-questions #66〜#68 として採り、`docs/spec.md`・Schema・シミュレータ・契約テスト（gw-01 の `request_ack_limited`）・CHANGELOG を直す。仕様の変更はすべて項目の追加か、書かれていなかった形の明記なので、トピックは `v1` のまま
2. **作品03 v0.9.7**：CR-2（request/ack に limited・applied）。CR-1 は今の実装で合うことを契約テストで確かめる
3. **作品04 v0.9.1**：v0.2.9 へ上げ、CR-1 の detail を画面・通知で使う、CR-2 の表示、CR-3 で `sim.live` を消す。open-questions の OQ-4・9・11・12 を決定にし、OQ-25 を足して決定にする
4. **作品01・02**：コードは変えない。作品02 は submodule を v0.2.9 に上げて確かめるだけ（必要なら）
5. **結合テスト v1.1.0**：共通仕様 v0.2.9・作品03 v0.9.7・作品04 v0.9.1 に上げ、開始時刻の差し替えをやめ、S5・S6 に request/ack の limited・applied の確認を足す。S9 に CLOCK\_SKEW・DEVICE\_OFFLINE の detail の確認を足す

決定（2026-12-18、io）：CR-1・2・3 とも推奨の A で採る。iot-common-spec の open-questions にある 「次の版の候補」の候補1（gw-01 が CLOCK\_SKEW を出すことのキットでの検査）はこの版では扱わず、候補のまま残す。候補2 は #66 に移す。
