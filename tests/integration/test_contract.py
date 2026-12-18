"""Phase 6：契約テストキットの自己テスト。

- 代役同士：各 role の代役を対象にすると、全チェックが合格する
- 壊した代役：わざと仕様に反する代役では、該当するチェックが不合格になる
前提は conftest.py を参照（ブローカーに接続できなければ skip）。
"""

from __future__ import annotations

import json
from collections import OrderedDict
from typing import Any

import pytest

from iotspec.clock import SystemClock, parse_ts
from iotspec.constants import KIND_EVENT, KIND_TELEMETRY, QOS_BY_KIND, TOPIC_FORMAT
from iotspec.contract.core import CheckResult, format_results
from iotspec.contract.runner import run_contract, standin_target
from iotspec.ids import new_ulid
from iotspec.quality import classify_clock_skew
from iotspec.sim.devices import Outgoing
from iotspec.sim.devices.app_01 import App01
from iotspec.sim.devices.gw_01_lite import CmdRecord, Gw01Lite
from iotspec.sim.devices.mcu_c_01 import McuC01
from iotspec.sim.devices.mcu_cpp_01 import McuCpp01
from iotspec.sim.mqtt import BrokerAddress
from iotspec.sim.simulation import Simulation

pytestmark = pytest.mark.integration


def _by_name(results: list[CheckResult]) -> dict[str, CheckResult]:
    return {r.name: r for r in results}


@pytest.mark.parametrize("role", ["mcu-cpp-01", "mcu-c-01", "gw-01", "app-01"])
async def test_self_test_all_checks_pass(broker: BrokerAddress, role: str) -> None:
    results = await run_contract(role, broker, standin_target(role))
    print(format_results(results))
    assert results
    assert [r.name for r in results if r.status != "passed"] == []


# ---------------------------------------------------------------- 壊した代役


def _device(sim: Simulation, device_id: str) -> Any:
    return sim.devices[device_id]


async def test_broken_mcu_cpp_reexecutes_duplicate_cmd_id(broker: BrokerAddress) -> None:
    def tweak(sim: Simulation) -> None:
        device: McuCpp01 = _device(sim, "mcu-cpp-01")
        device._dedup.get = lambda cmd_id, now: None  # type: ignore[method-assign]  # 重複を覚えない

    results = _by_name(
        await run_contract(
            "mcu-cpp-01", broker, standin_target("mcu-cpp-01", tweak), only=["duplicate_cmd_id"]
        )
    )
    print(format_results(list(results.values())))
    assert results["duplicate_cmd_id"].status == "failed"
    assert any("実行し直した" in f.message for f in results["duplicate_cmd_id"].failures)


class _AlwaysAllow:
    def try_acquire(self) -> bool:
        return True


class _NoLimits(dict[str, Any]):
    def get(self, key: str, default: Any = None) -> Any:
        return _AlwaysAllow()


async def test_broken_mcu_cpp_exceeds_publish_rate(broker: BrokerAddress) -> None:
    def tweak(sim: Simulation) -> None:
        device: McuCpp01 = _device(sim, "mcu-cpp-01")
        device._limiters = _NoLimits()  # type: ignore[assignment]  # 送信上限を守らない
        original = device.tick

        def flood() -> None:
            original()
            for _ in range(80):
                device._event("THRESHOLD_EXCEEDED", "warning", channel="temp_air")

        device.tick = flood  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "mcu-cpp-01", broker, standin_target("mcu-cpp-01", tweak), only=["ack", "publish_rate"]
        )
    )
    print(format_results(list(results.values())))
    assert results["publish_rate"].status == "failed"
    assert any("上限を超えて" in f.message for f in results["publish_rate"].failures)


async def test_broken_gw_changes_cmd_ref_on_retransmission(broker: BrokerAddress) -> None:
    def tweak(sim: Simulation) -> None:
        gw: Gw01Lite = _device(sim, "gw-01")
        original = gw._transmit

        def transmit(record: CmdRecord, now: Any, *, count_attempt: bool = True) -> bool:
            if count_attempt and record.attempts >= 1 and record.cmd_ref is not None:
                gw._in_flight.pop(record.cmd_ref, None)  # 再送のたびに新しい cmd_ref を振ってしまう
                record.cmd_ref = gw._next_cmd_ref
                gw._next_cmd_ref += 1
                gw._in_flight[record.cmd_ref] = record
            return original(record, now, count_attempt=count_attempt)

        gw._transmit = transmit  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "gw-01", broker, standin_target("gw-01", tweak), only=["uart_cmd_limits"]
        )
    )
    print(format_results(list(results.values())))
    assert results["uart_cmd_limits"].status == "failed"
    assert any("cmd_ref が変わった" in f.message for f in results["uart_cmd_limits"].failures)


async def test_broken_app_makes_random_schedule_request_id(
    broker: BrokerAddress, monkeypatch: pytest.MonkeyPatch
) -> None:
    import iotspec.sim.devices.app_01 as app_module

    # スケジュール実行のたびに違う request_id を作ってしまう
    monkeypatch.setattr(
        app_module, "schedule_request_id", lambda schedule_id, planned_at: new_ulid(SystemClock())
    )

    def tweak(sim: Simulation) -> None:
        assert isinstance(_device(sim, "app-01"), App01)

    results = _by_name(
        await run_contract(
            "app-01",
            broker,
            standin_target("app-01", tweak),
            only=["schedule_request_id"],
            options={"duration_s": 8},
        )
    )
    print(format_results(list(results.values())))
    assert results["schedule_request_id"].status == "failed"
    assert any("決定的な request_id" in f.message for f in results["schedule_request_id"].failures)


async def test_broken_mcu_c_does_not_resend_upstream_lost(broker: BrokerAddress) -> None:
    """v0.2.6 #54：回復したとき LOST を送り直さない（v0.2.5 までの動き）。"""

    def tweak(sim: Simulation) -> None:
        mcu: McuC01 = _device(sim, "mcu-c-01")
        original = mcu._send_event
        sent: set[str] = set()

        def send_event(code: str, severity: str, from_state: int, to_state: int) -> None:
            if code == "UPSTREAM_LOST" and code in sent:
                return
            sent.add(code)
            original(code, severity, from_state, to_state)

        mcu._send_event = send_event  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "mcu-c-01", broker, standin_target("mcu-c-01", tweak), only=["upstream_lost_restored"]
        )
    )
    print(format_results(list(results.values())))
    assert results["upstream_lost_restored"].status == "failed"
    assert any("送り直さず" in f.message for f in results["upstream_lost_restored"].failures)


class _NeverForget(OrderedDict[int, tuple[int, int, int, int]]):
    def clear(self) -> None:
        return None


async def test_broken_mcu_c_keeps_cmd_refs_across_gw_restart(broker: BrokerAddress) -> None:
    """v0.2.6 #57：gw が再起動しても cmd_ref の記憶を消さない。"""

    def tweak(sim: Simulation) -> None:
        mcu: McuC01 = _device(sim, "mcu-c-01")
        mcu._acks = _NeverForget()

    results = _by_name(
        await run_contract(
            "mcu-c-01", broker, standin_target("mcu-c-01", tweak), only=["cmd_ref_after_gw_restart"]
        )
    )
    print(format_results(list(results.values())))
    assert results["cmd_ref_after_gw_restart"].status == "failed"
    assert any(
        "前の起動の cmd_ref" in f.message for f in results["cmd_ref_after_gw_restart"].failures
    )


async def test_broken_gw_goes_online_without_state(broker: BrokerAddress) -> None:
    """v0.2.6 #56：有効なフレームが戻っただけで online に戻す（v0.2.5 までの動き）。"""

    def tweak(sim: Simulation) -> None:
        gw: Gw01Lite = _device(sim, "gw-01")
        gw._request_recovery_state = lambda requested: gw._back_online()  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "gw-01",
            broker,
            standin_target("gw-01", tweak),
            # ゴールデンで online にしてから、途絶 → 回復
            only=["golden_conversion", "bridged_offline_state", "uart_recovery_get_status"],
        )
    )
    print(format_results(list(results.values())))
    assert results["uart_recovery_get_status"].status == "failed"
    failures = results["uart_recovery_get_status"].failures
    assert any("STATE を受ける前に online" in f.message for f in failures)


async def test_broken_app_publishes_boot_before_online(broker: BrokerAddress) -> None:
    """v0.2.6 #58：BOOT を state（online）より先に出す。"""

    def tweak(sim: Simulation) -> None:
        app: App01 = _device(sim, "app-01")
        original = app.start

        def start() -> None:
            original()
            app.outbox.reverse()

        app.start = start  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "app-01", broker, standin_target("app-01", tweak), only=["boot_after_online"]
        )
    )
    print(format_results(list(results.values())))
    assert results["boot_after_online"].status == "failed"
    assert any("より先に来た" in f.message for f in results["boot_after_online"].failures)


async def test_broken_app_renews_lease_with_same_request_id(broker: BrokerAddress) -> None:
    """v0.2.7 #59：リースの更新に、応答を受けた request_id を使い回す。"""

    def tweak(sim: Simulation) -> None:
        app: App01 = _device(sim, "app-01")

        def renew(now: Any) -> None:
            for hold in app.holds:
                if hold.next_at <= now < hold.until:
                    app._transmit(app.requests[hold.request_ids[0]])  # 新しい request_id を作らない
                    while hold.next_at <= now:
                        hold.next_at += hold.interval

        app._renew = renew  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "app-01",
            broker,
            standin_target("app-01", tweak),
            only=["lease_renewal"],
            options={"duration_s": 20},
        )
    )
    print(format_results(list(results.values())))
    assert results["lease_renewal"].status == "failed"
    assert any("応答を受けた request_id" in f.message for f in results["lease_renewal"].failures)


async def test_broken_app_publishes_clock_skew(broker: BrokerAddress) -> None:
    """v0.2.8 #65：他の機器の時刻ずれを、app-01 名義の CLOCK_SKEW で MQTT に出す。"""

    def tweak(sim: Simulation) -> None:
        app: App01 = _device(sim, "app-01")
        telemetry = TOPIC_FORMAT.format(site=app.site, device_id="+", kind=KIND_TELEMETRY)
        original_subscriptions = app.subscriptions
        original_handle = app.handle_message

        def subscriptions() -> list[str]:
            return [*original_subscriptions(), telemetry]

        def handle_message(topic: str, payload: bytes) -> None:
            if not topic.endswith("/" + KIND_TELEMETRY):
                original_handle(topic, payload)
                return
            message = json.loads(payload)
            if classify_clock_skew(parse_ts(message["ts"]), app.clock.now()) == "skew":
                event = app.builder.build(
                    KIND_EVENT,
                    {
                        "code": "CLOCK_SKEW",
                        "severity": "warning",
                        "detail": {"device_id": message["device_id"], "ts": message["ts"]},
                    },
                )
                app.outbox.append(
                    Outgoing(app.topic(KIND_EVENT), event.to_dict(), QOS_BY_KIND[KIND_EVENT], False)
                )

        app.subscriptions = subscriptions  # type: ignore[method-assign]
        app.handle_message = handle_message  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "app-01",
            broker,
            standin_target("app-01", tweak),
            only=["no_clock_skew_event"],
            options={"duration_s": 2},
        )
    )
    print(format_results(list(results.values())))
    assert results["no_clock_skew_event"].status == "failed"
    assert any(
        "CLOCK_SKEW を発行した" in f.message for f in results["no_clock_skew_event"].failures
    )


async def test_broken_gw_sends_cmd_without_expires_at(broker: BrokerAddress) -> None:
    """v0.2.7 #60：再送の cmd に expires_at を付けない。"""

    def tweak(sim: Simulation) -> None:
        gw: Gw01Lite = _device(sim, "gw-01")
        original = gw._send_mqtt_cmd

        def send(request: Any, now: Any) -> Any:
            record = original(request, now)
            record.payload.pop("expires_at", None)  # 再送の cmd から expires_at が消える
            return record

        gw._send_mqtt_cmd = send  # type: ignore[method-assign]

    results = _by_name(
        await run_contract("gw-01", broker, standin_target("gw-01", tweak), only=["cmd_expires_at"])
    )
    print(format_results(list(results.values())))
    assert results["cmd_expires_at"].status == "failed"
    assert any("expires_at がない" in f.message for f in results["cmd_expires_at"].failures)


async def test_broken_gw_returns_failed_before_expires_at(
    broker: BrokerAddress, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v0.2.7 #60：再送を使い切った時点（8秒）で failed を返す（v0.2.6 までの動き）。"""
    import iotspec.sim.devices.gw_01_lite as gw_module

    monkeypatch.setattr(gw_module, "CMD_TIMED_OUT_AFTER_S", 8)

    def tweak(sim: Simulation) -> None:
        assert isinstance(_device(sim, "gw-01"), Gw01Lite)

    results = _by_name(
        await run_contract("gw-01", broker, standin_target("gw-01", tweak), only=["cmd_expires_at"])
    )
    print(format_results(list(results.values())))
    assert results["cmd_expires_at"].status == "failed"
    assert any("expires_at＋余裕より前" in f.message for f in results["cmd_expires_at"].failures)


async def test_broken_gw_does_not_copy_limited(
    broker: BrokerAddress, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v0.2.9 #67：cmd/ack の limited・applied を request/ack に写さない（v0.2.8 までの動き）。"""
    import iotspec.sim.devices.gw_01_lite as gw_module

    monkeypatch.setattr(gw_module, "_limits", lambda ack: {})
    results = _by_name(
        await run_contract("gw-01", broker, standin_target("gw-01"), only=["request_ack_limited"])
    )
    print(format_results(list(results.values())))
    assert results["request_ack_limited"].status == "failed"
    messages = [f.message for f in results["request_ack_limited"].failures]
    assert any("limited が写っていない" in m for m in messages)
    assert any("applied が写っていない" in m for m in messages)


async def test_broken_mcu_cpp_executes_expired_cmd(broker: BrokerAddress) -> None:
    """v0.2.7 #60：expires_at を見ずに実行する。"""

    def tweak(sim: Simulation) -> None:
        device: McuCpp01 = _device(sim, "mcu-cpp-01")
        original = device.handle_message

        def handle(topic: str, payload: bytes) -> None:
            message = json.loads(payload)
            if isinstance(message.get("payload"), dict):
                message["payload"].pop("expires_at", None)
            original(topic, json.dumps(message).encode())

        device.handle_message = handle  # type: ignore[method-assign]

    results = _by_name(
        await run_contract(
            "mcu-cpp-01", broker, standin_target("mcu-cpp-01", tweak), only=["expired_cmd"]
        )
    )
    print(format_results(list(results.values())))
    assert results["expired_cmd"].status == "failed"
    failures = results["expired_cmd"].failures
    assert any("rejected（expired）で弾かない" in f.message for f in failures)
    assert any("期限切れの cmd を実行した" in f.message for f in failures)


async def test_mcu_c_01_contract_needs_no_broker() -> None:
    """作品01（UART だけ）の契約テストは、ブローカーに接続できなくても行える。"""
    unreachable = BrokerAddress("127.0.0.1", 1)
    results = await run_contract(
        "mcu-c-01", unreachable, standin_target("mcu-c-01"), only=["ack", "frame_encoding"]
    )
    print(format_results(results))
    assert [r.status for r in results] == ["passed", "passed"]
