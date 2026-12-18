# Changelog

## v0.2.9（2026-12-18）

作品04 の開発と結合テスト v1.0.0 で見つかった空白を、3つの変更案（CR-1〜3。[docs/design/cr-v0.2.9.md](docs/design/cr-v0.2.9.md)）で決めました
（[docs/open-questions.md](docs/open-questions.md) #66〜#68）。作業中に見つかった `DATA_DROPPED` の数え方も決めました（#69）。
**トピックのメジャー版は `v1` のまま**で、UART・ゴールデン（35件）は変えていません。どれも項目の追加か、書かれていなかった形の明記です。
v0.2.8 のサンプル電文とゴールデンは v0.2.9 でもすべて通ります。ただし CR-1 で、次の4つのコードの event は `detail` が必須になりました
（作品03 v0.9.6・作品04 v0.9.0 が出す形は、そのまま通ります）。

### 決定（#66：event の detail、CR-1）

- `CLOCK_SKEW` は `{device_id, ts}`：ずれた電文の発信元と、その電文の元の ts（受信時刻に置き換える前）
- `DATA_DROPPED` は `{source, count}`：捨てた場所の名前（空でない文字列。値は列挙しない）と、前回知らせてから捨てた件数（1以上の整数。数え方は #69）
- `DEVICE_OFFLINE`・`DEVICE_ONLINE` は `{device_id}`：切れた・戻った機器
- いずれも必須で、`schemas/event.schema.json` で検査する。spec.md 第6章

### 決定（#67：request/ack の limited・applied、CR-2）

- `request/ack` の `done` に、任意の項目 `limited`（真偽値）・`applied`（object）を足す
- 作品03 は、その request から作った指令の cmd/ack（`done`）にあれば、そのまま写す。無ければ付けない。
  指令を伴わない `done`（EMERGENCY の解除の承認）にも、`done` 以外の status にも付けない（後者は `schemas/request_ack.schema.json` で検査する）
- spec.md 第3章・第4章

### 決定（#68：シミュレータの開始時刻、CR-3）

- `iotspec-sim run --start now|<ISO 8601 の時刻>` で、シナリオの開始時刻を上書きする。指定しなければ今のまま（シナリオの start）
- `now` は起動時の現在時刻（UTC、ミリ秒）。時刻は電文の ts と同じ形（ミリ秒・末尾 Z）。不正な値は終了コード 2
- 等速以外で流すと、仮想時刻は現在時刻から離れていく

### 決定（#69：DATA_DROPPED の source と count）

- `count` はその event の `source` で捨てた件数。`source` ごとに独立に数え、またいで足さない。合計を見せたい受け手は `source` ごとに足す
- 区間は、同じ `source` について前回知らせてから（起動後の最初は起動から）。起動からの累計ではない。作品03 v0.9.6・作品04 v0.9.0 の実装と同じ
- `source` は閉じた列挙にしない。既知の値は、作品03 の `history`・`history_queue`・`mqtt_out` と作品04 の `db_writer`。受け手は未知の値を受け流す
- 知らせそのものが失われると、作品03 はその分を繰り越さない。足した値は実際より少ないことがある
- spec.md 第6章。Schema の検査は変えていない（説明だけ）

### 契約キット

- gw-01：`request_ack_limited`（キットが mcu-cpp-01 の役で cmd に `limited: true`・`applied` を返し、request/ack の `done` に同じ値が載ることを確かめる）
- 代役 gw_01_lite：MQTT・UART のどちらの指令からも `limited`・`applied` を写す
- 自己テスト：壊した代役（`limited`・`applied` を写さない）が不合格になることを確かめる
- 共通の `schema` チェックで、上の4つのコードの `detail` も検査される

### そのほか

- open-questions の「v0.2.9 の候補」の候補2 は #66 に移した。候補1（gw-01 が `CLOCK_SKEW` を出すことの検査）は扱わず、候補のまま残す
- spec.md 第1章の「現在は」の版が v0.2.7 のままだったのを直した
- README・docs/contract-tests.md の取り込みの例を `@v0.2.9` に。CLAUDE.md に、書類だけの PR では版を変えない規約を足した

### 各作品への影響

- 作品01・02：コードの変更なし
- 作品03（v0.9.7）：**request/ack の `done` に、指令の cmd/ack の `limited`・`applied` を写す**。CR-1 と #69 は今の実装（v0.9.6）で合う。
  キットの `request_ack_limited` が新しく掛かる
- 作品04（v0.9.1）：`detail` を画面と通知で使える。「安全制約により {applied} で実行」を表示できる（`limited` が無ければ「分からない」と扱う。失敗ではない）。
  `DATA_DROPPED` の件数は `source` ごとに見せる。合計を出すときは届いた `count` を `source` ごとに足す（累計として上書きしない）。
  足した値は「少なくともこの件数」で、正確な総数とは言わない。作品03 の `source` は3つあり、知らない `source` も名前をそのまま見せて、捨てない。
  `envmgr.sim.live` を消して `--start now` を使える
- 結合テスト（v1.1.0）：開始時刻の差し替えをやめて `--start now` を使える。request/ack の `limited`・`applied` と、event の `detail` を確かめられる

## v0.2.8（2026-12-11）

作品04 の設計で見つかった、`CLOCK_SKEW` の発行元のあいまいさを直しました（[docs/open-questions.md](docs/open-questions.md) #65）。
**トピックのメジャー版は `v1` のまま**で、電文の Schema・UART・ゴールデン（35件）は変えていません。
v0.2.7 の電文は v0.2.8 でもすべて通ります。変わるのは、`CLOCK_SKEW` を発行する作品です。

### 決定（#65：CLOCK_SKEW の発行元）

- `CLOCK_SKEW` を MQTT に出すのは作品03（`gw-01`）だけ。作品03 は、受け取った他の機器の電文について判定する（同一デバイス1時間1回まで。今のまま）
- 作品04 は時刻ずれを判定してよいが、MQTT には出さず、自分の記録と `/health` に残す
- `gw-01` 自身の時刻ずれは作品03 には判定できない。作品04 が `gw-01` の電文について判定し、作品04 の記録と画面で見えるようにする
- 理由：発行元を一つにして、同じ時刻ずれのイベントが2件出ないようにする。他の機器についてのイベントを `app-01` 名義で出すと、誰が検知したかが紛らわしい
- spec.md 第5章（時刻ずれの行と、その説明）・第6章（`CLOCK_SKEW` の発行元を「03」に）

### 契約キット

- app-01：`no_clock_skew_event`（観測の時間のあとに、キットが mcu-cpp-01 の役で ts が10分ずれた telemetry を送り、対象が `CLOCK_SKEW` を発行しないことを確かめる）
- 自己テスト：壊した代役（時刻ずれを `app-01` 名義の `CLOCK_SKEW` で発行する）が不合格になることを確かめる
- gw-01：既存の検査と代役（gw_01_lite）は決定と合っている。どちらも `CLOCK_SKEW` を扱っておらず、代役は他の名義でも出さない。
  作品03 が `CLOCK_SKEW` を出すことは、キットでは確かめていない（作品03 の単体テストで確かめている）

### そのほか

- README・docs/contract-tests.md の取り込みの例を `@v0.2.8` に

### 各作品への影響

- 作品01：なし
- 作品02：なし
- 作品03：なし。v0.9.6 は時刻ずれを判定して `CLOCK_SKEW` を `gw-01` 名義（warning、同一デバイス1時間1回、`detail` は `{device_id, ts}`）で出している（`Core.cpp`）
- 作品04：**`CLOCK_SKEW` を MQTT に出さない**。時刻ずれは判定してよく、自分の記録と `/health` に残す。`gw-01` 自身の時刻ずれは作品04 にしか分からないので、
  記録と画面で見えるようにする。キットの `no_clock_skew_event` が新しく掛かる

## v0.2.7（2026-12-10）

結合テスト（`io0323/iot-system-integration`）の P3 で見つかった2件を決めました（CR-1〜3。
[docs/open-questions.md](docs/open-questions.md) #59〜#64、結合テストの open-questions #7・#8、作品03 の open-questions #23）。
**トピックのメジャー版は `v1` のまま**で、電文の Schema・UART・ゴールデン（35件）は変えていません（`expires_at` はもとから任意の項目）。
v0.2.6 の電文は v0.2.7 でもすべて通ります。変わるのは、リースの更新の担い手と、指令の期限と失敗の時刻です。

### 決定（#59：request から作ったリースの更新、CR-1）

- request から作ったリースは、要求元（作品04）が lease_s/3 ごとに**新しい request_id** の request を送り直して更新する。
  作品03 はそれを新しい cmd_id の cmd にし、request のリースを自分では更新しない（作品03 #23 と同じ）
- 同じ request_id の送り直しは、作品03 が重複として現在の状態を返すだけで更新にならない（1時間の重複排除）
- スケジュール実行の送り直しは、送り直す時刻を planned_at にした新しい予定実行として作る（request_id は決定的なまま）
- 「03 は lease_s/3 ごとに新しい cmd_id で送り直す」は、作品03 自身のルールの hold にだけ掛かる
- 理由：リースは上位が落ちたら制御を手放すための仕組みで、作品03 が作品04 の代わりに更新すると、作品04 が落ちても制御が残る
- spec.md 第4章「リース」

### 決定（#60〜#63：指令の期限と、失敗と返したあとの実行、CR-2）

- 作品03 は MQTT のデバイスへの cmd に `expires_at`＝**最初の送信＋10秒**（再送の最大時間8秒＋余裕2秒）を付ける。再送も同じ値
- デバイスは `expires_at` を過ぎて届いた cmd を `rejected`（`expired`）で弾き、実行しない（第3章のとおり）
- 作品03 は ack が来ないまま **`expires_at`＋2秒（最初の送信＋12秒）** を過ぎてから TIMED_OUT とし、要求元に `failed`（`target_offline`）。
  それまでに届いた ack は使う
- a. 時計（#61）：cmd を受けるデバイスは時刻を同期してから MQTT に接続し、一度同期したら以後も同期済みとして扱う（作品02 の現行の動き）。
  余裕の2秒は時計のずれと配送の時間に当てる（作品02 の NTP サーバーは作品03）
- b. `failed` の意味（#62）：「期限までに実行を確認できなかった」。実際の状態は telemetry（`actuators[].level`・`owner`）で確かめる
- c. UART（#63）：同じ規則は当てない。中継のバッファがなく、作品01 は止まると IWDG で約0.5秒（最大約0.94秒）のうちに再起動するので、
  再送の時間を超えて CMD が残らない。UART の TIMED_OUT（最初の送信＋8秒）は変えない
- 定数：`CMD_EXPIRY_MARGIN_S`（2）・`CMD_EXPIRES_AFTER_S`（10）・`CMD_TIMED_OUT_AFTER_S`（12）
- spec.md 第3章・第4章（新しい節「指令の期限と、失敗と返したあとの実行」と「区間ごとの約束」の表）

### 決定（#64：契約キット、CR-3）

- app-01：`lease_renewal`（lease_s/3 ごとに新しい request_id で更新する。更新を観測しなければ省略）
- gw-01：`cmd_expires_at`（キットが mcu-cpp-01 の役で ack を返さず、cmd の expires_at と failed の時刻を確かめる）
- mcu-cpp-01：`expired_cmd`（期限切れの cmd を rejected（expired）で弾いて実行しない。期限内の cmd は done）
- 代役：app_01 にシナリオの `hold_s`（その間リースを更新する）、gw_01_lite に request_rules の result `cmd`
  （MQTT のデバイスに expires_at 付きの cmd を送り、上の時刻で TIMED_OUT。キットの自己テストの代役で使う）。scenario.schema.json に2項目
- 自己テスト：壊した代役（応答を受けた request_id で更新する、再送の cmd に expires_at がない、8秒で failed を返す、
  expires_at を見ずに実行する）がそれぞれ不合格になることを確かめる

### そのほか

- spec.md 第4章の「作品04が再起動して同じ予定を送り直して。03が…」の脱字を直した
- README・docs/contract-tests.md の取り込みの例を `@v0.2.7` に

### 各作品への影響

- 作品01：なし（UART には expires_at を当てない。#63）
- 作品02：なし。過ぎた cmd を rejected（expired）で弾く動き（`command_service.cpp`）と、SNTP の同期のあとに MQTT に接続する動き（作品02 の #64・#67）は
  すでにある。キットの `expired_cmd` が新しく掛かる
- 作品03：**MQTT のデバイスへの cmd に expires_at（最初の送信＋10秒）を付け、再送も同じ値にする。TIMED_OUT を最初の送信＋12秒に遅らせ、
  それまでに届いた ack を使う**。request のリースは更新しない（今のまま、#23）。キットの `cmd_expires_at` が新しく掛かる
- 作品04：**設計への影響がある**。
  - リースを保ちたい操作（手動の「つけっぱなし」やスケジュールの区間など）は、lease_s/3 ごとに新しい request_id の request を送り直す。
    やめるときは送り直しをやめる（リースは期限で切れる）か、release の request を送る。作品04 が落ちれば更新が止まり、制御は自然に手放される
  - スケジュール実行の送り直しは、送り直す時刻を planned_at にした決定的な request_id で作る（再起動しても重複として弾かれる）
  - `failed` は「期限までに確認できなかった」と表示し、「実行されなかった」とは言わない。telemetry の出力（level・owner）を並べて見せる
  - キットの `lease_renewal` が新しく掛かる（観測の時間のうちに更新を1つ含めると確かめられる）

## v0.2.6（2026-12-06）

結合テスト（`io0323/iot-system-integration`）で見つかった UART の仕様の空白を埋めました（CR-1〜5。
[docs/open-questions.md](docs/open-questions.md) #54〜#58、結合テストの open-questions #2・#3・#5・#6、findings F1）。
**トピックのメジャー版は `v1` のまま**で、Schema・UART のフレームの形式・ゴールデン（35件）は変えていません。
v0.2.5 の電文とフレームは v0.2.6 でもすべて通ります。変わるのは、回線断・再起動のまわりの**動き**と、それを確かめる契約テストです。

### 決定（#54：断の間の UPSTREAM_LOST、CR-1）

- 作品01は、上位の HEARTBEAT が戻ったら UPSTREAM_LOST を送り直してから UPSTREAM_RESTORED を送る（LOST → RESTORED の順）
- 送り直す LOST は**新しいフレーム**（EVENT の次の seq、その時点の uptime_ms）。前のフレームをそのまま送らない（uptime_ms の減少が作品03に再起動と誤解される）
- 受信側は、RESTORED より前に続いた LOST を1回の断として扱う
- spec.md 第7章「変換の決め事（v0.2.6）」・状態遷移と EVENT の表

### 決定（#55：再送切れの failed の reason、CR-2）

- 作品03が指令の再送を使い切った（TIMED_OUT）ときは、要求元に `failed`、reason `target_offline`（spec.md 第4章の表）
- 作品03 v0.9.3 の現行値（`RequestHandler.cpp`）をそのまま採った。request_ack の Schema の enum にある値で、Schema は変えていない

### 決定（#56：UART デバイスを online に戻す条件、CR-3）

- 作品03は、HEARTBEAT の途絶で offline にした UART デバイスから有効なフレームを再び受けたら、GET_STATUS で STATE を求める。
  受けた STATE で online の state（bridged_by 付き）を発行し、そのあと DEVICE_ONLINE を出す。**STATE を受けるまでは offline のまま**
- STATE を待つ間：uptime_ms が減っていなければ（同じ起動）TELEMETRY・EVENT・ACK は普段どおり変換する。減っていれば STATE待ち（破棄）
- GET_STATUS は普段の指令と同じく2秒・最大3回の再送。使い切ったら offline のまま、次の有効なフレームで再び求める（STATE が返れば最長8秒で online）
- 作品03の起動直後も、作品01から最初のフレームを受けたら GET_STATUS で STATE を求める
- spec.md 第7章

### 決定（#57：作品03の再起動をまたぐ cmd_ref、CR-4）

- cmd_ref の重複の記憶は作品03の1回の起動の中だけで効く。作品01は、作品03からの HEARTBEAT の uptime_ms が前より減ったら記憶を消す
- 作品03は起動後、最初の CMD（起動直後の GET_STATUS を含む）より前に HEARTBEAT を送る
- **HEARTBEAT の形式は変えない**（すでに双方向で `uptime_ms:u32` を持つ）。spec.md 第4章・第7章

### 決定（#58：契約テストの BOOT とキットの検査、CR-5）

- MQTT で直接送るデバイス（作品02・03・04）は、起動ごとに1回、自分の state（online）のあとに BOOT を送る（spec.md 第6章に明記）
- 契約テストに次のチェックを足した（[docs/contract-tests.md](docs/contract-tests.md)）
  - 共通（MQTT の全 role）：`boot_after_online`（BOOT が1回、state（online）のあと、reset_reason 付き。`--target-cmd` が必要）
  - mcu-c-01：`upstream_lost_restored` に「戻ったら LOST を新しいフレームで送り直してから RESTORED」を足した。`cmd_ref_after_gw_restart` を追加
  - gw-01：`startup_heartbeat_get_status`（最初の CMD より前に HEARTBEAT、最初の CMD は GET_STATUS。`--target-cmd` が必要）、
    `uart_recovery_get_status`（回復後の GET_STATUS、STATE までは offline、STATE で online → DEVICE_ONLINE）を追加
- 代役（シミュレータ）を同じ動きにした：mcu_c_01（#54・#57）、gw_01_lite（#56。起動時の BOOT も）、app_01（起動時の BOOT）

### そのほか

- 代役の gw_01_lite は、壊れたフレーム（CRC・COBS・長さ・種別）を生存の証拠にしない（offline から戻す・生存時刻の更新に使わない）
- 自己テスト：新しいチェックごとに、壊した代役（LOST を送り直さない、gw の再起動で cmd_ref を忘れない、STATE なしで online に戻す、
  BOOT を state より先に出す）で不合格になることを確かめる
- README・docs/contract-tests.md の取り込みの例を `@v0.2.6` に

### 各作品への影響

- 作品01：**CR-1**：上位の HEARTBEAT が戻ったら UPSTREAM_LOST を新しいフレームで送り直してから UPSTREAM_RESTORED。
  **CR-4**：作品03からの HEARTBEAT の uptime_ms が減ったら cmd_ref の記憶を消す。契約テストの `upstream_lost_restored`（強化）と
  `cmd_ref_after_gw_restart`（新規）で確かめる
- 作品02：なし（キットの `boot_after_online` が新しく掛かる。起動時に state（online）→ BOOT の順で送っていればそのまま通る）
- 作品03：**CR-3**：offline にした UART デバイスは、有効なフレームで GET_STATUS → STATE で online → DEVICE_ONLINE（今は次の定期の
  STATE まで待つ）。待つ間の変換は uptime_ms 次第。CR-2（`target_offline`）と CR-4（起動時に HEARTBEAT を先に送る、最初のフレームで
  GET_STATUS）は v0.9.3 がすでに満たしているので変更なし。キットの `startup_heartbeat_get_status`・`uart_recovery_get_status`・
  `boot_after_online`（自分の BOOT。findings F1）で確かめる
- 作品04：電文の扱いの変更はない。断のあとに UPSTREAM_LOST が2件（断の間と回復時）届くことがあるが、RESTORED より前に続いた LOST は
  1回の断として扱えばよい。キットの `boot_after_online` が app-01 にも掛かるので、起動時に state（online）のあとに BOOT を1回送る

## v0.2.5（2026-12-04）

作品02（mcu-cpp-01）の変更案（作品02 `docs/design/03-common-spec-cr-v0.2.5.md`、CR-1〜3）を取り込みました
（[docs/open-questions.md](docs/open-questions.md) #51〜#53、作品02 の open-questions #7・#150・#142）。
**トピックのメジャー版は `v1` のまま**です。v0.2.4 の電文は v0.2.5 でもすべて通ります。新しく捨てられるのは、
`detail.platform_reason` が文字列でない・空の BOOT だけです（いま送る作品はありません）。UART とゴールデンは変えていません。

### 決定（#51：リセット要因の割り当ての原則、CR-1）

- `software` は意図した再起動（コマンドによる再起動・OTA など）だけ。ソフトウェアの異常による再起動（パニック・HardFault・
  ウォッチドッグ）は `watchdog`。MQTT で直接送るデバイスにも、作品03自身にも同じ原則を当てる
- 値の一覧（7値）と UART の reset_reason の番号は変えない。spec.md 第6章の BOOT の行と、common.schema.json の reset_reason の description

### 決定（#52：BOOT の platform_reason、CR-2）

- MQTT で直接送る BOOT は `detail.platform_reason`（文字列、空でない、任意）に機器のリセット要因の名前を入れてよい
  （例：ESP-IDF の `ESP_RST_POWERON`）。値は列挙しない。診断用で、制御には使わない
- 作品03が UART の BOOT を変換するときは、`detail` を `{"reset_reason": ...}` だけにし、`platform_reason` は付けない
  （spec.md 第7章の #38 の文を、対象が分かる書き方に直した）
- event の Schema の BOOT の分岐に `platform_reason`（string、minLength 1。必須ではない）

### 決定（#53：mcu-cpp-01 の2チャネル、CR-3）

- `profiles/mcu-cpp-01.yaml` に `temp_aux`（degC、2000ms）・`humidity_aux`（pct_rh、2000ms）を追加（作品02が P8 で足した SHT31）
- mcu_cpp_01 の代役を使うシナリオ（normal_day・duplicate_and_gap・sensor_fault）と、キットの自己テストの信号
  （`src/iotspec/contract/runner.py` の `_SIGNALS_CPP`）に2チャネル分の信号を足した
- **mcu_cpp_01 の代役を使うシナリオは、2チャネル分の信号がないと読み込めない**（「temp_aux の信号がない」で止まる）

### そのほか

- samples：valid に `event__boot_platform_reason`、invalid に `event__boot_platform_reason_not_string`・`event__boot_platform_reason_empty`
- テスト：同梱の mcu-cpp-01 のプロファイルが7チャネルであること、temp_aux の信号がないシナリオが拒否されること
- 契約テストのチェック・代役のコード・UART・ゴールデン（35件）は変更なし
- README・docs/contract-tests.md の取り込みの例を `@v0.2.5` に

### 各作品への影響

- 作品01：なし
- 作品02：`ESP_RST_PANIC` を `watchdog` にする1行とそのテスト（#51）。iotspec を v0.2.5 に上げる。`platform_reason` はすでに送っている（#52）
- 作品03：電文の扱いの変更はない（UART の BOOT の変換は今のまま。`platform_reason` は付けない）。
  **注意：mcu_cpp_01 の代役を使う自前のシナリオがあれば、v0.2.5 に上げると「temp_aux の信号がない」で読み込めなくなる。
  `temp_aux`・`humidity_aux` の信号を2行足す**。mcu-cpp-01 のチャネルを設定や画面に書き出していれば2つ足す
- 作品04：**作品03と同じシナリオの注意**（mcu_cpp_01 の代役を使う自前のシナリオに `temp_aux`・`humidity_aux` の信号を2行足す）。
  表示に mcu-cpp-01 の2チャネルが増える。BOOT の詳細に `platform_reason` を出してよい（任意）。reset_reason の表示の意味が作品間でそろう

## v0.2.4（2026-12-02）

作品03（gw-01）が履歴の書き込み失敗で自動的に ALERT に入れるよう、SYSTEM_MODE_CHANGED の `reason` に値を足しました
（[docs/open-questions.md](docs/open-questions.md) #49、作品03 の open-questions #59）。**トピックのメジャー版は `v1` のまま**で、
Schema・UART・ゴールデンは変えていません。v0.2.3 の電文は v0.2.4 でもすべて通ります。

### 決定（#49：履歴の書き込みによる ALERT）

- SYSTEM_MODE_CHANGED の `reason` に `"history_write_failed"`（履歴の書き込みに失敗して ALERT に入る）と
  `"history_write_recovered"`（書き込みが回復し、ALERT に入れたルールも無いので NORMAL に戻る）を追加
- 作品03は、すでに ALERT・EMERGENCY なら変えない。ルールが残っていれば ALERT のまま、ルールの解除で戻る。キューの満杯では ALERT に入らない（DATA_DROPPED）
- spec.md 第6章、samples の valid に2件（`event__system_mode_changed_history_write_failed`・`..._recovered`）

### 決定（#50：作業中の版番号）

- 作業中のブランチの pyproject の版は `0.2.x.devN`、タグを付けるコミットで正式な番号にする（CLAUDE.md）

## v0.2.3（2026-11-26）

作品03（gw-01）の品質の件数と自己監視を telemetry で公開できるようにしました（作品03 の変更案
`docs/design/03-common-spec-cr-v0.2.3.md`、[docs/open-questions.md](docs/open-questions.md) #45）。
あわせて作品03 の Phase 4 で必要になった点、EMERGENCY の解除の承認（#46）、ルールの通知の重大度（#47）、SYSTEM_MODE_CHANGED の重大度と detail（#48）を含めました。
**トピックのメジャー版は `v1` のまま**で、変更は値の追加と、gw-01 のプロファイルの追加です。
v0.2.2 の電文は v0.2.3 の Schema でもすべて通ります。ただし RULE_FIRED は `detail.rule_id` が、SYSTEM_MODE_CHANGED は
`detail.from`・`detail.to` が必須になりました（RULE_FIRED は第6章がもともと `detail.rule_id` としていたもの、
SYSTEM_MODE_CHANGED は v0.2.2 まで detail の形が決まっていなかったもので、どちらもまだ発行する作品はありません）。

### 決定（#45）

- 単位に `count` を追加（起動からの累積件数、boot_id ごとに0から）。telemetry の Schema は unit が count のとき value を0以上の整数に制限する
- `profiles/gw-01.yaml` の channels：品質の件数8つ（count、60秒）と自己監視4つ（cpu_temp〔degC〕・cpu_usage・mem_used・disk_used〔pct〕、10秒）
- gw-01 は2種類を別々の telemetry で発行する（件数は quality good、取得に失敗した自己監視は fault）
- HOST_RESOURCE_HIGH・NORMAL の detail は `{channel, value, threshold}`

### 決定（#46：EMERGENCY の解除の承認）

- 作品04からの承認は request の `{target: "gw-01", op: "set_mode", args: {mode: "NORMAL"}}`（kind manual）
- `profiles/gw-01.yaml` に `modes: [NORMAL, ALERT, EMERGENCY]` を追加（profile の Schema の modes に大文字を許した）
- 作品03は、条件が回復していれば accepted → done（`cmd_id` には承認の処理を表す ULID）を返して NORMAL に戻し、
  `SYSTEM_MODE_CHANGED` を発行する。回復していなければ rejected（`unsafe`）。NORMAL 以外への set_mode は rejected（`not_permitted`）
- spec.md 第4章「EMERGENCY の解除の承認（v0.2.3）」と第6章の SYSTEM_MODE_CHANGED

### 決定（#47：ルールの通知の重大度）

- RULE_FIRED の重大度は info〜critical で、ルールの notify の level に従う（notify のないルールは info）。RULE_CLEARED は info のまま
- RULE_FIRED の detail は `{rule_id, message?}`。event の Schema で RULE_FIRED の `detail.rule_id`（空でない文字列）を必須にした

### 決定（#48：SYSTEM_MODE_CHANGED の重大度と detail）

- 重大度は遷移先で決める：NORMAL は info、ALERT は warning、EMERGENCY は critical
- detail は `{from, to, reason}`。`from`・`to` は NORMAL・ALERT・EMERGENCY、`reason` は文字列で、ルールによる切替は
  発火したルールの `rule_id`、承認による解除は `"approved_by_request"` か `"approved_by_gwctl"`
- event の Schema で SYSTEM_MODE_CHANGED の `detail.from`・`detail.to` を必須・列挙で検査する（`reason` は文字列。
  重大度の対応は Schema では検査しない）

### そのほか

- spec.md：第2章（単位表、count は整数）、第3章（gw-01 の telemetry）、第5章（件数の公開とチャネルの意味）、第6章（HOST_RESOURCE の detail）
- samples：valid に `telemetry__gw_quality_counts`・`telemetry__gw_host_monitor`、invalid に `telemetry__count_negative`・`telemetry__count_fractional`
- samples（#46・#47）：valid に `request__approve_emergency_release`・`request_ack__approval_done`・`request_ack__approval_rejected_unsafe`・
  `request_ack__set_mode_emergency_not_permitted`・`event__rule_fired_critical`・`event__rule_fired_info_without_notify`、
  invalid に `request__set_mode_without_mode`・`event__rule_fired_without_detail`・`event__rule_fired_without_rule_id`・
  `event__rule_fired_message_not_string`
- samples（#48）：valid に `event__system_mode_changed_approved`・`event__system_mode_changed_by_rule`、invalid に
  `event__system_mode_changed_without_detail`・`event__system_mode_changed_without_from`・`event__system_mode_changed_unknown_mode`
- gw-01 簡易版（#46）：システムのモード（シナリオの `initial_mode`）と、gw-01 宛ての set_mode を承認として扱う振る舞い。
  シナリオに `emergency_condition_until_s`（その時刻まで条件が回復していない）を追加。シナリオ `emergency_approval` で
  app-01 の代役から承認を送れる
- gw-01 簡易版：state の channels をプロファイルから出し、件数（60秒）と自己監視（10秒、決まった値）の telemetry を発行する
- シナリオ：signals を全チャネル分求めるのは、信号から値を作る代役（mcu_cpp_01・mcu_c_01）だけにした
- UART・ゴールデンの変更はなし（ゴールデンは1バイトも変わらない）

### 各作品への影響

- 作品03：gw-01 の telemetry（件数60秒・自己監視10秒）を発行する。gw-01 の state の channels に12チャネルが載る。
  gw-01 宛ての set_mode NORMAL を EMERGENCY の解除の承認として扱う（#46）。RULE_FIRED の重大度を notify の level にし、
  detail に rule_id と message を入れる（#47）。SYSTEM_MODE_CHANGED の重大度を遷移先で決め、detail に from・to・reason を入れる（#48）
- 作品04：単位 `count` と gw-01 の telemetry を取り込んで表示する。HOST_RESOURCE の detail を読む。
  EMERGENCY の解除の承認を set_mode NORMAL の request で送り、rejected（unsafe・not_permitted）を表示する（#46）。
  RULE_FIRED を重大度と message で通知する（#47）。SYSTEM_MODE_CHANGED の detail（from・to・reason）を表示する（#48）
- 作品01・02：なし

## v0.2.2（2026-11-26）

作品01の実装前レビューで出た変更案 CR-1〜5（作品01 `docs/design/03-common-spec-cr-v0.2.2.md`）を取り込みました。
**トピックのメジャー版は `v1` のまま**で、変更はすべて UART の種別・コード値と Schema の項目の追加です。
v0.2.1 の電文は v0.2.2 の Schema でもすべて通ります。

### 決定（[docs/open-questions.md](docs/open-questions.md) の #37〜#44）

- **DIAG**（#37、CR-1）：UART に種別 DIAG（0x05、01→03、15バイト）を新設。作品01は GET_DIAG に DIAG → ACK(done) の順で返す。
  作品03は DIAG を MQTT に変換せず（破棄理由 `not_converted`）、履歴に残す。GET_DIAG は作品03の内部の操作で、その ACK も
  cmd/ack にしない（`not_converted`）
- **BOOT のリセット要因**（#38、CR-2）：UART の BOOT の `from` を reset_reason（0〜6）、`to` を 0 とする。MQTT の event の
  BOOT は `detail` を `{"reset_reason": ...}` だけにする。event の Schema で BOOT の `detail.reset_reason` を7値の列挙で検査
- **INTERLOCK**（#39、CR-3）：UART の EVENT code 9 INTERLOCK_ACTIVE（warning）、10 INTERLOCK_RELEASED（info）
- **ttl_s と expired**（#40、CR-4）：作品01は expired を返さない。SET_FAN_OVERRIDE の ttl_s は 1〜600、範囲外は rejected
  （invalid_arg）。expires_at を過ぎた指令は作品03が UART に送らずに終え、要求元に request/ack（rejected、expired）で伝える
- **状態遷移と EVENT**（#41、CR-5）：1回の状態遷移につき EVENT は1件。遷移→コードの表を spec.md 第7章に追加
- 代役 mcu-c-01 の内部の値を作品01の設計書に合わせた（#32 に追記）：しきい値 45／60／3℃、CRITICAL・SENSOR_FAULT の承認、
  状態ごとのファンの下限と limited、SET_THRESHOLD の拒否条件、1遷移1件の EVENT
- **INTERLOCK の契機と順序**（#42）：状態遷移と同時のときは遷移の EVENT の後に送り、「1遷移1件」には数えない。
  SET_FAN_OVERRIDE を受けた時点で下限に引き上げたときは ACK の後に ACTIVE。RELEASED は引き上げが終わったときすべて
- **expires_at の検査**（#43）：最初の送信の前だけ。再送の前には検査しない（作品03も同じ）
- **applied**（#44）：SET_FAN_OVERRIDE の ACK を変換するとき、status が accepted・done のときだけ cmd/ack に
  `applied: {"level": n}` を付ける。rejected・failed では付けない（ACK の applied の値は問わない）。UART の変換にだけ適用し、
  JSON Schema（cmd_ack）は厳しくしない（MQTT で直接 ack を送る作品02の電文は変わらない）。v0.2.1 の変換からの変更だが、
  影響はゴールデン17番に閉じる（rejected・failed の ACK を含むゴールデンは17番だけ）

### ゴールデン（`uart/golden/`、27件 → 35件）

- 変更：17番 `ack_rejected_expired` → `ack_rejected_invalid_arg`（ttl_s 範囲外の SET_FAN_OVERRIDE への ACK。cmd_ref 0xFFFF、
  reason invalid_arg）。#44 により変換後の cmd/ack に applied は付きません。17番以外の01〜27番は変わっていません
- 追加（同じセッションの続き）：28 `cmd_set_fan_override_ttl_max`（ttl_s 600）、29 `cmd_get_diag_internal`、30 `diag`
  （`expected.diag` に各項目）、31 `ack_get_diag_done`（not_converted）、32 `state_reboot_watchdog`、33 `event_boot_watchdog`
  （reset_reason watchdog）、34 `event_interlock_active`、35 `event_interlock_released`

### 契約テスト・ライブラリ

- role mcu-c-01：`boot_reset_reason`・`get_diag`・`ttl_s_range`・`no_expired` を追加
- role gw-01：`golden_conversion` で DIAG と GET_DIAG の ACK も流し、MQTT に出ないことを確かめる。相手役は GET_DIAG に
  DIAG → ACK を返す
- `iotspec.uart`：`Diag`、`RESET_REASON`、`BridgeResult.diag`・`internal_ack`、`UartBridge.internal_frame`
- シナリオ（mcu_c_01）：`reset_reason`・`acks_at_s` を追加
- gw-01 簡易版：expires_at の扱い（#40）、`submit_internal`（GET_DIAG）、`diag_history`

### 各作品への影響

- 作品01：GET_DIAG に DIAG を返す、BOOT の from に reset_reason、INTERLOCK（code 9・10）を送る、ゴールデン35件。
  INTERLOCK は遷移の EVENT の後・ACK の後に送り、RELEASED は引き上げが終わったときすべてで送る（#42）。
  rejected・failed の ACK の applied は何を入れてもよい（#44。ゴールデン17番の期待値は applied なし）
- 作品03：DIAG・GET_DIAG の ACK を変換しない、BOOT の detail、expires_at を過ぎた指令を送らない（検査は最初の送信の前だけ。#43）。
  rejected・failed の SET_FAN_OVERRIDE の cmd/ack に applied を付けない（#44）
- 作品04：BOOT の `detail.reset_reason`、INTERLOCK_ACTIVE／RELEASED を mcu-c-01 からも受ける。
  cmd/ack の applied は accepted・done のときだけ付くので、rejected・failed の ack から出力の値を読まない（#44）
- 作品02：変更なし（MQTT で直接送る cmd/ack には #44 を適用しない）

## v0.2.1（初回リリース、2026-11-20）

共通仕様 v0.2 の実体の初回リリースです。仕様の本文は [docs/spec.md](docs/spec.md)、
正は [schemas/](schemas/) です。**トピックのメジャー版は `v1` のまま**（`iot/v1/{site}/{device_id}/{kind}`）で、
v0.2.1 の変更はすべて項目の追加と、仕様に書かれていなかった点の確定です。

### 仕様 v0.2 の内容（v0.1 からの変更）

- `request/ack` トピックを追加（作品04が要求の結果を知る）
- cmd に `priority`・`lease_s`・`expires_at`・`origin` を追加し、`release` を定義（リースと優先度の調停）
- cmd/ack の `status` を accepted／done／rejected／failed に統一し、`limited`・`applied`・`reason` を追加
- 重複排除の決め事（記憶する ID の数と期間、前回結果の再送）。MQTT は発信元・kind ごとの `seq` 1,024個
- エンベロープに `boot_id` と任意の `uptime_ms` を追加
- state に `channels[]`（`period_ms`）と `actuators[]` を必須化
- データ品質の扱い（故障・stale・欠損・重複・時刻ずれ・遅延到着・形式不正）を統一
- イベントコードと重大度を定義
- UART に STATE 種別、双方向 HEARTBEAT、CMD の `ttl_s`、ACK の `limited`・`applied` を追加
- 共通シミュレータと契約テストを `iot-common-spec` に集約

### v0.2.1 で確定したこと（[docs/open-questions.md](docs/open-questions.md) の #1〜#36）

**電文と Schema**
- `boot_id` は全デバイスで16進小文字8桁（#9）。device_id は `{種別}-{言語}-{連番}`、言語部は省略可（#3）
- cmd：必須は `cmd_id`・`op`・`priority`。`lease_s` は省略時60秒で、`set_actuator` 以外では無視（#4・#13）。
  op ごとの args（`release` は `id`、`set_mode` は `mode`、`set_param` は未定義で unknown_op で拒否してよい）（#5）。`level` は0–1000の整数（#8）
- cmd/ack・request/ack：rejected・failed では `reason` 必須、request/ack の `cmd_id` は accepted・done で必須（#6・#7）。
  重複した cmd_id への ack は payload を前回と同じにし、エンベロープは新しく作る（#28）
- telemetry：`actuators[].owner` は任意で interlock・safety・manual・auto・schedule・local・none（#10・#24）。
  任意項目 `device_state` を追加（#17）。fault の `value` も数値（#11）
- state：任意項目 `bridged_by` を追加。作品03は UART デバイスの HEARTBEAT が3秒途絶えたら、そのデバイス名義の
  offline の state を retain で発行する（#36）
- offline の state（LWT など）は seq を進めず、受信側は seq の判定から外す（#29）。復旧コードの重大度は info（#30）
- スケジュール実行の request_id のハッシュ入力は `"{schedule_id}|{planned_at}"`（#14）。
  リースは受信時刻から数え、受信時刻＋lease_s ちょうどで切れる（#15）

**UART（作品01 ⇔ 作品03）**
- seq は方向・フレーム種別ごとの連番。作品03は種別ごとに32ビットへ広げて対応する kind の seq に使う（#25）
- STATE にない state の項目はデバイスプロファイル `profiles/{device_id}.yaml` から補う（#16）。
  TELEMETRY の state と EVENT の from・to は状態名で `device_state`・`detail.from_state/to_state` に（#17）
- `fw_version:u16` は `"{major}.{minor}"`（#18）。ACK の `applied` は SET_FAN_OVERRIDE のときだけ `{"level": n}`（#19）
- CMD の args（#20）、リースのない op の `ttl_s` は0（#21）、変換できないフレームは破棄して数える（#22）、
  STATE 待ちの EVENT・ACK も破棄し、作品01は STATE → BOOT の順に送る（#23）
- EVENT code 8 に UPSTREAM_RESTORED を追加（#34）。作品01への指令の「毎秒1件」には再送も含める（#33）

**シミュレータ・環境**
- シミュレータのコードは `src/iotspec/sim/`、シナリオは `sim/scenarios/`（#1、spec.md 第8章の図を更新）
- 仮想シリアルは「pty を作る」「指定パスを開く（pyserial）」の2モード（#2）
- MQTT のユーザー名は device_id、ACL で cmd は gw-01、request は app-01、request/ack は gw-01 だけが発行できる（#31）
- 作品02の代役の計測周期とインターロックの解除条件（#26・#27）
- v0.2 では扱わない：代役の内部値（#32）、開発用 Mosquitto のファイル権限の警告（#35）

### このリリースに含まれるもの

- `schemas/`：common・kind ごとの7件・profile・scenario の JSON Schema
- `samples/valid/`・`samples/invalid/`：サンプル電文（invalid はファイル名に理由）
- `uart/golden/`：UART ゴールデンフレーム27件
- `iotspec`（Python パッケージ）：検証（`iotspec.schema`）、ID・エンベロープ・品質・重複排除・リース、
  UART コーデックと変換の参照実装、共通シミュレータ（`iotspec-sim`）、契約テストキット（`iotspec-contract`）
- `deploy/`：Mosquitto の設定・ACL・パスワード作成スクリプト、シミュレータのイメージ
