"""role=gw-01（作品03）のチェック。

相手役は mcu-c-01（UART、契約テスト自身）と app-01（MQTT の request）。

対象（作品03）は、契約テストが作った pty（または --uart のポート）を
作品01のつながる UART として開き、
ブローカーに gw-01 として接続している前提。ゴールデンの照合は、作品01との UART のやり取りを
まだしていない（起動したての）対象に対して最初に行う。
"""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from pathlib import Path
from typing import Any

from iotspec.clock import SystemClock, parse_ts
from iotspec.constants import (
    CMD_ACK_TIMEOUT_S,
    CMD_EXPIRES_AFTER_S,
    CMD_EXPIRY_MARGIN_S,
    CMD_MAX_RETRIES,
    CMD_TIMED_OUT_AFTER_S,
    DEVICE_APP_01,
    DEVICE_MCU_C_01,
    DEVICE_MCU_CPP_01,
    KIND_CMD,
    KIND_CMD_ACK,
    KIND_EVENT,
    KIND_REQUEST,
    KIND_REQUEST_ACK,
    KIND_STATE,
    UART_ACK_TIMEOUT_S,
    UART_CMD_MAX_IN_FLIGHT,
    UART_CMD_MAX_RETRIES,
    UART_CMD_RATE_PER_S,
    UART_HEARTBEAT_LOSS_S,
    UART_HEARTBEAT_PERIOD_S,
    UART_OP_GET_DIAG,
    UART_OP_GET_STATUS,
)
from iotspec.contract.context import ContractContext, Observed, UartPeer
from iotspec.contract.core import Checker, Skip, check
from iotspec.ids import new_ulid
from iotspec.uart.frames import Ack, Cmd, Diag, Discarded, Frame, Heartbeat, State, Telemetry

ROLE = "gw-01"
GOLDEN_DIR = Path(__file__).resolve().parents[4] / "uart" / "golden"
GOLDEN_GAP_S = 0.3
LAST_GOLDEN_BOOT_ID = 0x00000002
"""ゴールデンの最後の起動の boot_id（32番）。以後の相手役のフレームはその続きとして送る。"""
SETTLE_S = 1.5
HOLD_ACKS_S = 6.0
REQUESTS = 6
FINISH_WAIT_S = 20.0
OFFLINE_MARGIN_S = 3.0
STARTUP_CMD_WAIT_S = 4.0
RECOVERY_GET_STATUS_WAIT_S = 2 * UART_HEARTBEAT_PERIOD_S + 2.0
"""回線が戻ってから GET_STATUS が来るまで待つ時間（有効なフレームは HEARTBEAT で1秒ごとに届く）。"""
RECOVERY_HOLD_S = 1.5
"""STATE を送らずに offline のままであることを確かめる時間。"""
RECOVERY_ONLINE_WAIT_S = 4.0
EXPIRY_WAIT_S = CMD_TIMED_OUT_AFTER_S + 8.0
"""request を送ってから failed を待つ時間（TIMED_OUT は最初の送信＋12秒の後）。"""
EXPIRES_TOLERANCE_S = 1.0
"""expires_at と「最初の送信＋10秒」の差の許容（送信と ts の採り方の揺らぎ）。"""
_MQTT_STATE = {
    "status": "online",
    "mode": "auto",
    "channels": [],
    "actuators": [{"id": "fan_main", "min": 0, "max": 1000, "max_on_s": None}],
    "fw_version": "contract",
}
"""相手役の mcu-cpp-01 が発行する online の state（ack は返さない）。"""
LIMITED_WAIT_S = 5.0
"""request_ack_limited で、cmd と最終結果をそれぞれ待つ時間。"""
LIMITED_APPLIED = {"level": 300}
"""request_ack_limited で mcu-cpp-01 の役が返す applied（要求の level 500 を丸めた値）。"""
_TIMING_TOLERANCE_S = 0.25
"""pty とイベントループの揺らぎを見込んだ時間の許容。"""


def _golden_dir() -> Path:
    bundled = Path(__file__).resolve().parents[2] / "_golden"
    return bundled if bundled.is_dir() else GOLDEN_DIR


def goldens() -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(_golden_dir().glob("*.json"))]


class Device:
    """作品01の役：CMD に ACK を返す（保留もできる）。直近の cmd_ref には前回の ACK を返す。

    GET_DIAG には DIAG → ACK（done）の順で返す（v0.2.2 #37）。
    """

    def __init__(self, peer: UartPeer) -> None:
        self.peer = peer
        self.hold = False
        self.cmds: list[tuple[float, Cmd]] = []
        self._acks: dict[int, tuple[int, int, int, int]] = {}
        peer.on_frame = self._on_frame

    def _on_frame(self, frame: Frame) -> None:
        if not isinstance(frame, Cmd):
            return
        self.cmds.append((time.monotonic(), frame))
        if not self.hold:
            self.ack(frame)

    def ack(self, frame: Cmd) -> None:
        fields = self._acks.get(frame.cmd_ref)
        if fields is None:
            applied = frame.args[0] if frame.args else 0
            fields = (1, 0, 0, applied)
            self._acks[frame.cmd_ref] = fields
        if frame.op == UART_OP_GET_DIAG:
            self.peer.send(
                Diag(self.peer.next_seq(Diag.TYPE), self.peer.uptime_ms(), 1, 0, 0, 0, 0, 0)
            )
        self.peer.send(Ack(self.peer.next_seq(Ack.TYPE), frame.cmd_ref, *fields))

    def release(self) -> None:
        self.hold = False
        latest: dict[int, Cmd] = {}
        for _, cmd in self.cmds:
            latest[cmd.cmd_ref] = cmd
        for cmd in latest.values():
            self.ack(cmd)


def device(ctx: ContractContext) -> Device:
    if ctx.uart is None:
        raise Skip("仮想シリアルがない")
    existing = ctx.options.get("device")
    if existing is None:
        existing = ctx.options["device"] = Device(ctx.uart)
    assert isinstance(existing, Device)
    return existing


def comparable(message: dict[str, Any]) -> dict[str, Any]:
    """照合に使う項目（msg_id と ts は対象の採番・受信時刻なので除く）。"""
    keep = ("schema", "device_id", "seq", "boot_id", "ts_source", "uptime_ms", "payload")
    return {k: message.get(k) for k in keep}


@check(
    ROLE,
    "golden_conversion",
    "UART のゴールデンフレームを順に送ると、期待どおりのエンベロープに変換される"
    "（DIAG と GET_DIAG の ACK は MQTT に出ない）",
    order=5,
)
async def golden_conversion(ctx: ContractContext, c: Checker) -> None:
    dev = device(ctx)
    # ACK は対象が採番した cmd_ref と結び付かないので、電文にならないもの（GET_DIAG の ACK）だけ送る
    rx = [
        g
        for g in goldens()
        if g["direction"] == "01->03"
        and (g["frame"]["type"] != "ACK" or g["expected"]["envelope"] is None)
    ]
    if not rx:
        raise Skip("ゴールデンが見つからない")
    started = time.monotonic()
    for g in rx:
        dev.peer.send_raw(bytes.fromhex(g["hex"]))
        await asyncio.sleep(GOLDEN_GAP_S)
    await asyncio.sleep(SETTLE_S)
    expected = [g for g in rx if g["expected"]["envelope"] is not None]
    observed = [
        o
        for o in ctx.observer.select(device_id=DEVICE_MCU_C_01, since=started)
        if o.kind != "cmd/ack"
        and o.message is not None
        and not o.retain
        and o.message.get("payload", {}).get("status") != "offline"
    ]
    c.expect(
        len(observed) == len(expected),
        "変換された電文の数が違う",
        expected=f"{len(expected)}件（{', '.join(g['name'] for g in expected)}）",
        actual=f"{len(observed)}件",
    )
    for g, o in zip(expected, observed, strict=False):
        assert o.message is not None
        want, got = comparable(g["expected"]["envelope"]), comparable(o.message)
        for key in want:
            c.expect(
                want[key] == got[key],
                f"ゴールデン {g['name']} の {key} が違う",
                ref=o.ref(),
                expected=want[key],
                actual=got[key],
            )
        c.expect(
            o.message.get("ts_source") == "gateway", "ts_source が gateway でない", ref=o.ref()
        )
    # STATE より前・再起動の検知のあとは GET_STATUS で STATE を求める（第7章）
    asked = [cmd for at, cmd in dev.cmds if at >= started and cmd.op == UART_OP_GET_STATUS]
    c.expect(
        bool(asked), "STATE 待ちになっても GET_STATUS を送ってこない", expected="GET_STATUS の CMD"
    )
    # DIAG と GET_DIAG の ACK（not_converted）が電文になっていない
    silent = [g["name"] for g in rx if g["expected"]["discarded"] == "not_converted"]
    c.expect(
        len(silent) >= 2 and len(observed) == len(expected),
        "DIAG または GET_DIAG の ACK が MQTT の電文になった",
        expected=f"{', '.join(silent)} は電文にしない",
        actual=f"{len(observed)}件",
    )
    # 以後の相手役のフレームは、ゴールデンの最後の起動の続きとして送る
    dev.peer.reset_uptime(3000)
    dev.peer.set_next_seq(State.TYPE, 1)
    ctx.options["golden_done"] = True


@check(
    ROLE,
    "startup_heartbeat_get_status",
    "起動後、最初の CMD より前に HEARTBEAT を送り、最初の CMD は GET_STATUS（STATE を求める）"
    "（v0.2.6 #56・#57）",
    order=6,
    needs_target_control=True,
)
async def startup_heartbeat_get_status(ctx: ContractContext, c: Checker) -> None:
    dev = device(ctx)
    if not dev.cmds:
        # ゴールデンを送っていない（--only）ときは、STATE より前のフレームを1つ送る
        dev.peer.send(Telemetry(dev.peer.next_seq(Telemetry.TYPE), 500, 2500, 0, 1, 0))
        await dev.peer.wait_frame(lambda f: isinstance(f, Cmd), STARTUP_CMD_WAIT_S)
    frames = [r.frame for r in dev.peer.received if not isinstance(r.frame, Discarded)]
    first_cmd = next((i for i, f in enumerate(frames) if isinstance(f, Cmd)), None)
    if not c.expect(first_cmd is not None, "起動後に CMD（GET_STATUS）が来ない"):
        return
    assert first_cmd is not None
    first_heartbeat = next((i for i, f in enumerate(frames) if isinstance(f, Heartbeat)), None)
    c.expect(
        first_heartbeat is not None and first_heartbeat < first_cmd,
        "最初の CMD より前に HEARTBEAT を送っていない（作品01が gw の再起動に気づけない）",
        expected="HEARTBEAT → CMD",
        actual=[type(f).__name__ for f in frames[: first_cmd + 1]],
    )
    cmd = frames[first_cmd]
    assert isinstance(cmd, Cmd)
    c.expect(
        cmd.op == UART_OP_GET_STATUS,
        "起動後の最初の CMD が GET_STATUS でない",
        ref=f"cmd_ref={cmd.cmd_ref}",
        expected=f"op 0x{UART_OP_GET_STATUS:02x}",
        actual=f"op 0x{cmd.op:02x}",
    )


async def _requests(ctx: ContractContext, count: int, base_level: int) -> list[dict[str, Any]]:
    sent = []
    for i in range(count):
        payload = {
            "request_id": new_ulid(SystemClock()),
            "kind": "manual",
            "target": DEVICE_MCU_C_01,
            "op": "set_actuator",
            "args": {"id": "fan_main", "level": base_level + i * 10},
            "lease_s": 30,
        }
        await ctx.publish_as(DEVICE_APP_01, KIND_REQUEST, payload, topic_device=DEVICE_APP_01)
        sent.append(payload)
    return sent


def _acks_for(ctx: ContractContext, request_id: str, since: float) -> list[Observed]:
    return [
        o
        for o in ctx.observer.select(kind=KIND_REQUEST_ACK, since=since)
        if o.message is not None and o.message.get("payload", {}).get("request_id") == request_id
    ]


@check(
    ROLE,
    "uart_cmd_limits",
    f"作品01への CMD は毎秒{UART_CMD_RATE_PER_S}件（再送を含む）・"
    f"未完了{UART_CMD_MAX_IN_FLIGHT}件まで、"
    f"ACK が{UART_ACK_TIMEOUT_S}秒来なければ同じ cmd_ref で最大{UART_CMD_MAX_RETRIES}回再送",
    order=20,
)
async def uart_cmd_limits(ctx: ContractContext, c: Checker) -> None:
    dev = device(ctx)
    dev.peer.start_heartbeat()
    dev.peer.send(State(dev.peer.next_seq(State.TYPE), 0x0103, LAST_GOLDEN_BOOT_ID, 2000))
    await asyncio.sleep(SETTLE_S)
    dev.hold = True
    started = time.monotonic()
    sent = await _requests(ctx, REQUESTS, 100)
    await asyncio.sleep(HOLD_ACKS_S)
    held = [(at, cmd) for at, cmd in dev.cmds if at >= started]
    dev.release()
    c.expect(bool(held), "request を送っても CMD が来ない", expected="SET_FAN_OVERRIDE の CMD")
    # 毎秒1件（再送を含む）
    for (a, _), (b, cmd) in itertools.pairwise(held):
        c.expect(
            b - a >= 1 / UART_CMD_RATE_PER_S - _TIMING_TOLERANCE_S,
            "CMD の間隔が毎秒1件の制限より短い",
            ref=f"cmd_ref={cmd.cmd_ref}",
            expected=f"{1 / UART_CMD_RATE_PER_S:g}秒以上",
            actual=f"{b - a:.2f}秒",
        )
    # 未完了は4件まで（ACK を保留している間に出てきた cmd_ref の数）
    refs = {cmd.cmd_ref for _, cmd in held}
    c.expect(
        len(refs) <= UART_CMD_MAX_IN_FLIGHT,
        "未完了の指令が上限を超えた",
        expected=f"{UART_CMD_MAX_IN_FLIGHT}件以下",
        actual=len(refs),
    )
    # 再送は同じ cmd_ref（同じ指令が別の cmd_ref で送られていないか）
    by_content: dict[tuple[int, tuple[int, ...]], set[int]] = {}
    for _, cmd in held:
        by_content.setdefault((cmd.op, cmd.args), set()).add(cmd.cmd_ref)
    for (op, args), content_refs in by_content.items():
        c.expect(
            len(content_refs) == 1,
            "同じ指令の再送で cmd_ref が変わった",
            ref=f"op=0x{op:02x} args={args}",
            expected="1つの cmd_ref",
            actual=sorted(content_refs),
        )
    resent = [cmd for _, cmd in held if sum(1 for _, x in held if x.cmd_ref == cmd.cmd_ref) > 1]
    c.expect(
        bool(resent), "ACK を返さなくても再送しない", expected=f"{UART_ACK_TIMEOUT_S}秒後に再送"
    )
    for ref in {cmd.cmd_ref for cmd in resent}:
        times = [at for at, cmd in held if cmd.cmd_ref == ref]
        c.expect(
            len(times) <= 1 + UART_CMD_MAX_RETRIES,
            "再送の回数が多すぎる",
            ref=f"cmd_ref={ref}",
            expected=f"{1 + UART_CMD_MAX_RETRIES}回以下",
            actual=len(times),
        )
        for a, b in itertools.pairwise(times):
            c.expect(
                b - a >= UART_ACK_TIMEOUT_S - _TIMING_TOLERANCE_S,
                "ACK を待たずに再送した",
                ref=f"cmd_ref={ref}",
                expected=f"{UART_ACK_TIMEOUT_S}秒以上",
                actual=f"{b - a:.2f}秒",
            )
    # ACK を返したあとは、すべての request が done になる
    deadline = time.monotonic() + FINISH_WAIT_S
    while time.monotonic() < deadline:
        if all(
            any(
                o.message["payload"]["status"] == "done"
                for o in _acks_for(ctx, r["request_id"], started)
                if o.message
            )
            for r in sent
        ):
            break
        await asyncio.sleep(0.2)
    for r in sent:
        statuses = [
            o.message["payload"]["status"]
            for o in _acks_for(ctx, r["request_id"], started)
            if o.message
        ]
        c.expect(
            "done" in statuses,
            "ACK を返したのに request が done にならない",
            ref=f"request_id={r['request_id']}",
            expected="done",
            actual=statuses,
        )


@check(
    ROLE,
    "request_ack",
    "request に accepted（cmd_id 付き）→ done を返し、同じ request_id の再送には現在の状態を返す",
    order=30,
)
async def request_ack(ctx: ContractContext, c: Checker) -> None:
    dev = device(ctx)
    dev.hold = False
    dev.peer.start_heartbeat()
    started = time.monotonic()
    (request,) = await _requests(ctx, 1, 250)
    deadline = time.monotonic() + FINISH_WAIT_S / 2
    while time.monotonic() < deadline:
        if any(
            o.message and o.message["payload"]["status"] == "done"
            for o in _acks_for(ctx, request["request_id"], started)
        ):
            break
        await asyncio.sleep(0.2)
    acks = [
        o.message["payload"] for o in _acks_for(ctx, request["request_id"], started) if o.message
    ]
    statuses = [a["status"] for a in acks]
    c.expect(
        statuses[:1] == ["accepted"],
        "最初の応答が accepted でない",
        ref=f"request_id={request['request_id']}",
        expected="accepted",
        actual=statuses,
    )
    c.expect(
        "done" in statuses,
        "最終結果 done が返らない",
        ref=f"request_id={request['request_id']}",
        expected="done",
        actual=statuses,
    )
    cmd_ids = {a.get("cmd_id") for a in acks}
    c.expect(
        len(cmd_ids) == 1 and None not in cmd_ids,
        "accepted と done の cmd_id が同じでない",
        ref=f"request_id={request['request_id']}",
        actual=cmd_ids,
    )
    again = time.monotonic()
    await ctx.publish_as(DEVICE_APP_01, KIND_REQUEST, request, topic_device=DEVICE_APP_01)
    found = await ctx.observer.wait_for(
        lambda o: (
            o.kind == KIND_REQUEST_ACK
            and (o.message or {}).get("payload", {}).get("request_id") == request["request_id"]
        ),
        5.0,
        since=again,
    )
    if c.expect(
        found is not None,
        "同じ request_id の再送に応答がない",
        ref=f"request_id={request['request_id']}",
    ):
        assert found is not None and found.message is not None
        p = found.message["payload"]
        c.expect(
            p["status"] == "done",
            "再送への応答が現在の状態（done）でない",
            ref=found.ref(),
            expected="done",
            actual=p["status"],
        )
        c.expect(
            p.get("cmd_id") in cmd_ids,
            "再送への応答の cmd_id が前回と違う",
            ref=found.ref(),
            expected=cmd_ids,
            actual=p.get("cmd_id"),
        )


def _is_cmd_to(o: Observed, device_id: str, cmd_id: str | None) -> bool:
    if o.device_id != device_id or o.kind != KIND_CMD or o.message is None:
        return False
    return cmd_id is None or o.message.get("payload", {}).get("cmd_id") == cmd_id


@check(
    ROLE,
    "cmd_expires_at",
    "MQTT のデバイスへの cmd に expires_at（最初の送信＋10秒）を付け、再送も同じ値。"
    "ack が来なければ failed（target_offline）を返すのは expires_at＋余裕（2秒）の後（v0.2.7 #60）",
    order=35,
)
async def cmd_expires_at(ctx: ContractContext, c: Checker) -> None:
    # 相手役の mcu-cpp-01：online の state を出し、cmd には答えない
    await ctx.publish_as(DEVICE_MCU_CPP_01, KIND_STATE, _MQTT_STATE, topic_device=DEVICE_MCU_CPP_01)
    await asyncio.sleep(SETTLE_S)
    started = time.monotonic()
    request_id = new_ulid(SystemClock())
    payload: dict[str, Any] = {
        "request_id": request_id,
        "kind": "manual",
        "target": DEVICE_MCU_CPP_01,
        "op": "set_actuator",
        "args": {"id": "fan_main", "level": 500},
        "lease_s": 30,
    }
    await ctx.publish_as(DEVICE_APP_01, KIND_REQUEST, payload, topic_device=DEVICE_APP_01)

    def final(o: Observed) -> bool:
        p = (o.message or {}).get("payload", {})
        return (
            o.kind == KIND_REQUEST_ACK
            and p.get("request_id") == request_id
            and p.get("status") in ("done", "failed", "rejected")
        )

    result = await ctx.observer.wait_for(final, EXPIRY_WAIT_S, since=started)
    acks = [o.message["payload"] for o in _acks_for(ctx, request_id, started) if o.message]
    cmd_id = next((a.get("cmd_id") for a in acks if a.get("cmd_id")), None)
    cmds = [
        o for o in ctx.observer.select(since=started) if _is_cmd_to(o, DEVICE_MCU_CPP_01, cmd_id)
    ]
    if not c.expect(
        bool(cmds),
        "request を送っても mcu-cpp-01 への cmd が来ない",
        ref=f"request_id={request_id}",
        actual=[a.get("status") for a in acks],
    ):
        return
    first = cmds[0]
    assert first.message is not None
    expires = [(o.message or {}).get("payload", {}).get("expires_at") for o in cmds]
    c.expect(
        all(isinstance(e, str) for e in expires),
        "cmd に expires_at がない",
        ref=first.ref(),
        expected="すべての cmd（再送を含む）に expires_at",
        actual=expires,
    )
    c.expect(
        len(set(expires)) == 1,
        "再送の cmd の expires_at が最初の送信と違う",
        ref=first.ref(),
        actual=sorted({str(e) for e in expires}),
    )
    if isinstance(expires[0], str):
        window = (parse_ts(expires[0]) - parse_ts(first.message["ts"])).total_seconds()
        retry_s = CMD_ACK_TIMEOUT_S * (1 + CMD_MAX_RETRIES)
        c.expect(
            retry_s <= window <= CMD_EXPIRES_AFTER_S + EXPIRES_TOLERANCE_S,
            "expires_at が「最初の送信＋10秒」でない（再送の最大時間を覆わない、または長すぎる）",
            ref=first.ref(),
            expected=f"最初の送信＋{CMD_EXPIRES_AFTER_S}秒（{retry_s}〜"
            f"{CMD_EXPIRES_AFTER_S + EXPIRES_TOLERANCE_S:g}秒）",
            actual=f"{window:.3f}秒",
        )
    if not c.expect(
        result is not None and result.message is not None,
        "ack を返さない mcu-cpp-01 への request に最終結果が返らない",
        ref=f"request_id={request_id}",
        expected=f"{EXPIRY_WAIT_S:g}秒以内に failed",
    ):
        return
    assert result is not None and result.message is not None
    p = result.message["payload"]
    c.expect(
        (p["status"], p.get("reason")) == ("failed", "target_offline"),
        "再送を使い切った指令の最終結果が failed（target_offline）でない",
        ref=result.ref(),
        expected="failed（target_offline）",
        actual=f"{p['status']}（{p.get('reason')}）",
    )
    if isinstance(expires[0], str):
        late = (parse_ts(result.message["ts"]) - parse_ts(expires[0])).total_seconds()
        c.expect(
            late >= CMD_EXPIRY_MARGIN_S,
            "failed を expires_at＋余裕より前に返した（失敗と返した指令が、まだ実行されうる）",
            ref=result.ref(),
            expected=f"expires_at（{expires[0]}）＋{CMD_EXPIRY_MARGIN_S}秒以後",
            actual=f"expires_at{late:+.3f}秒（{result.message['ts']}）",
        )
        c.expect(
            result.at - first.at >= CMD_EXPIRES_AFTER_S - _TIMING_TOLERANCE_S,
            "failed が最初の cmd から expires_at までの時間より早く届いた",
            ref=result.ref(),
            expected=f"{CMD_EXPIRES_AFTER_S}秒以上",
            actual=f"{result.at - first.at:.2f}秒",
        )


@check(
    ROLE,
    "request_ack_limited",
    "request から作った指令の cmd/ack（done）の limited・applied を、request/ack の done に"
    "そのまま写す（v0.2.9 #67）",
    order=36,
)
async def request_ack_limited(ctx: ContractContext, c: Checker) -> None:
    # 相手役の mcu-cpp-01：online の state を出し、cmd に「安全制限で丸めた」と答える
    await ctx.publish_as(DEVICE_MCU_CPP_01, KIND_STATE, _MQTT_STATE, topic_device=DEVICE_MCU_CPP_01)
    await asyncio.sleep(SETTLE_S)
    started = time.monotonic()
    request_id = new_ulid(SystemClock())
    payload: dict[str, Any] = {
        "request_id": request_id,
        "kind": "manual",
        "target": DEVICE_MCU_CPP_01,
        "op": "set_actuator",
        "args": {"id": "fan_main", "level": 500},
        "lease_s": 30,
    }
    await ctx.publish_as(DEVICE_APP_01, KIND_REQUEST, payload, topic_device=DEVICE_APP_01)

    def response(o: Observed, *statuses: str) -> bool:
        p = (o.message or {}).get("payload", {})
        return (
            o.kind == KIND_REQUEST_ACK
            and p.get("request_id") == request_id
            and p.get("status") in statuses
        )

    # 対象が自分のルールで出す cmd と取り違えないように、accepted の cmd_id で cmd を選ぶ
    accepted = await ctx.observer.wait_for(
        lambda o: response(o, "accepted", "rejected", "failed"), LIMITED_WAIT_S, since=started
    )
    p = (accepted.message or {}).get("payload", {}) if accepted is not None else {}
    if not c.expect(
        p.get("status") == "accepted" and isinstance(p.get("cmd_id"), str),
        "mcu-cpp-01 への request が accepted（cmd_id 付き）にならない",
        ref=accepted.ref() if accepted is not None else f"request_id={request_id}",
        expected="accepted",
        actual=p.get("status"),
    ):
        return
    cmd_id = str(p["cmd_id"])
    cmd = await ctx.observer.wait_for(
        lambda o: _is_cmd_to(o, DEVICE_MCU_CPP_01, cmd_id), LIMITED_WAIT_S, since=started
    )
    if not c.expect(
        cmd is not None,
        "request を送っても mcu-cpp-01 への cmd が来ない",
        ref=f"request_id={request_id}",
        expected=f"cmd_id={cmd_id}",
    ):
        return
    ack = {
        "cmd_id": cmd_id,
        "status": "done",
        "limited": True,
        "applied": LIMITED_APPLIED,
        "reason": None,
    }
    await ctx.publish_as(DEVICE_MCU_CPP_01, KIND_CMD_ACK, ack, topic_device=DEVICE_MCU_CPP_01)
    result = await ctx.observer.wait_for(
        lambda o: response(o, "done", "failed", "rejected"), LIMITED_WAIT_S, since=started
    )
    if not c.expect(
        result is not None,
        "cmd/ack（done）を返しても request に最終結果が返らない",
        ref=f"request_id={request_id}",
        expected=f"{LIMITED_WAIT_S:g}秒以内に done",
    ):
        return
    assert result is not None and result.message is not None
    p = result.message["payload"]
    c.expect(
        p["status"] == "done",
        "安全制限で丸めた指令（cmd/ack は done）の最終結果が done でない",
        ref=result.ref(),
        expected="done",
        actual=p["status"],
    )
    for key in ("limited", "applied"):
        c.expect(
            key in p and p[key] == ack[key],
            f"request/ack の done に cmd/ack の {key} が写っていない",
            ref=result.ref(),
            expected=ack[key],
            actual=p.get(key),
        )


@check(
    ROLE,
    "bridged_offline_state",
    f"UART デバイスが{UART_HEARTBEAT_LOSS_S}秒途絶えると、そのデバイス名義の offline の state を"
    "bridged_by 付き・retain で発行する",
    order=40,
)
async def bridged_offline_state(ctx: ContractContext, c: Checker) -> None:
    dev = device(ctx)
    online = [
        o
        for o in ctx.observer.select(device_id=DEVICE_MCU_C_01, kind=KIND_STATE)
        if o.message and o.message["payload"]["status"] == "online" and not o.retain
    ]
    c.expect(bool(online), "UART デバイスの online の state を観測していない")
    for o in online:
        assert o.message is not None
        c.expect(
            o.message["payload"].get("bridged_by") == ctx.device_id,
            "UART デバイスの state に bridged_by がない",
            ref=o.ref(),
            expected=ctx.device_id,
            actual=o.message["payload"].get("bridged_by"),
        )
    await dev.peer.stop_heartbeat()
    dev.hold = True
    stopped = time.monotonic()
    found = await ctx.observer.wait_for(
        lambda o: (
            o.device_id == DEVICE_MCU_C_01
            and o.kind == KIND_STATE
            and (o.message or {}).get("payload", {}).get("status") == "offline"
        ),
        UART_HEARTBEAT_LOSS_S + OFFLINE_MARGIN_S,
        since=stopped,
    )
    if not c.expect(
        found is not None,
        "UART デバイスの途絶で offline の state が発行されない",
        expected=f"{UART_HEARTBEAT_LOSS_S}秒後",
    ):
        return
    assert found is not None and found.message is not None
    c.expect(
        found.message["payload"].get("bridged_by") == ctx.device_id,
        "offline の state に bridged_by がない",
        ref=found.ref(),
        expected=ctx.device_id,
    )
    retained = await ctx.retained(ctx.topic(DEVICE_MCU_C_01, KIND_STATE))
    c.expect(
        retained is not None and retained["payload"]["status"] == "offline",
        "offline の state が retain されていない",
        actual=None if retained is None else retained["payload"]["status"],
    )
    ctx.options["uart_offline"] = True


def _is_online_state(o: Observed) -> bool:
    return (
        o.device_id == DEVICE_MCU_C_01
        and o.kind == KIND_STATE
        and not o.retain
        and (o.message or {}).get("payload", {}).get("status") == "online"
    )


def _is_device_online(ctx: ContractContext, o: Observed) -> bool:
    payload = (o.message or {}).get("payload", {})
    return (
        o.device_id == ctx.device_id
        and o.kind == KIND_EVENT
        and payload.get("code") == "DEVICE_ONLINE"
        and payload.get("detail", {}).get("device_id") == DEVICE_MCU_C_01
    )


@check(
    ROLE,
    "uart_recovery_get_status",
    "回線断で offline にした UART デバイスから有効なフレームが戻ると GET_STATUS で STATE を求め、"
    "STATE を受けるまでは offline のまま（同じ起動なら変換は続ける）、STATE で online の state と"
    "DEVICE_ONLINE を出す（v0.2.6 #56）",
    order=45,
)
async def uart_recovery_get_status(ctx: ContractContext, c: Checker) -> None:
    if not ctx.options.get("uart_offline"):
        raise Skip("UART デバイスを offline にできていない（bridged_offline_state が先に要る）")
    dev = device(ctx)
    dev.hold = True  # GET_STATUS に答えない（STATE を送るまで offline のままか確かめる）
    resumed = time.monotonic()
    dev.peer.start_heartbeat()  # 同じ起動の続き（uptime_ms は減らない）
    dev.peer.send(Telemetry(dev.peer.next_seq(Telemetry.TYPE), dev.peer.uptime_ms(), 2400, 0, 1, 0))
    asked = await dev.peer.wait_frame(
        lambda f: isinstance(f, Cmd) and f.op == UART_OP_GET_STATUS,
        RECOVERY_GET_STATUS_WAIT_S,
        since=resumed,
    )
    c.expect(
        asked is not None,
        "有効なフレームが戻っても GET_STATUS で STATE を求めない",
        expected=f"{RECOVERY_GET_STATUS_WAIT_S:g}秒以内に GET_STATUS",
    )
    await asyncio.sleep(RECOVERY_HOLD_S)
    early = [
        o
        for o in ctx.observer.messages
        if o.at >= resumed and (_is_online_state(o) or _is_device_online(ctx, o))
    ]
    c.expect(
        not early,
        "STATE を受ける前に online に戻した",
        ref=early[0].ref() if early else None,
        expected="STATE を受けるまで offline",
    )
    converted = [
        o
        for o in ctx.observer.select(device_id=DEVICE_MCU_C_01, since=resumed)
        if o.kind == "telemetry" and not o.retain
    ]
    c.expect(
        bool(converted),
        "STATE 待ちの間、同じ起動の TELEMETRY を変換しない",
        expected="telemetry 1件以上",
    )
    answered = time.monotonic()
    dev.peer.send(State(dev.peer.next_seq(State.TYPE), 0x0103, LAST_GOLDEN_BOOT_ID, 2000))
    dev.release()  # 保留した GET_STATUS に ACK を返す
    online = await ctx.observer.wait_for(_is_online_state, RECOVERY_ONLINE_WAIT_S, since=answered)
    if not c.expect(
        online is not None,
        "STATE を受けても UART デバイスの online の state を発行しない",
        expected=f"{RECOVERY_ONLINE_WAIT_S:g}秒以内",
    ):
        return
    assert online is not None and online.message is not None
    c.expect(
        online.message["payload"].get("bridged_by") == ctx.device_id,
        "online の state に bridged_by がない",
        ref=online.ref(),
        expected=ctx.device_id,
    )
    event = await ctx.observer.wait_for(
        lambda o: _is_device_online(ctx, o), RECOVERY_ONLINE_WAIT_S, since=answered
    )
    c.expect(
        event is not None,
        "online に戻しても DEVICE_ONLINE を出さない",
        expected=f"detail.device_id={DEVICE_MCU_C_01}",
    )
