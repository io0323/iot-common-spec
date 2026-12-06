"""role=mcu-c-01（作品01）のチェック。相手役は gw-01 簡易版と同じ UART の上位役（契約テスト自身）。

契約テストが pty を作り（--uart がなければ）、対象はそのパスを開く。
契約テストは1秒ごとに HEARTBEAT を送る。
ゴールデンフレームとの一致は2段で確かめる：作品01の符号化そのものは uart/golden/ を使った作品01側の
単体テスト（docs/contract-tests.md）、ここでは受けた全フレームが参照実装と同じバイト列に符号化されることを確かめる。
"""

from __future__ import annotations

import asyncio
import time

from iotspec.clock import SystemClock
from iotspec.constants import (
    DEVICE_GW_01,
    UART_ACK_TIMEOUT_S,
    UART_HEARTBEAT_PERIOD_S,
    UART_OP_CLEAR_OVERRIDE,
    UART_OP_GET_DIAG,
    UART_OP_GET_STATUS,
    UART_OP_SET_FAN_OVERRIDE,
    UART_RESET_REASONS,
    UART_SEQ_MODULO,
    UART_TTL_MAX_S,
    UART_TTL_MIN_S,
    UART_UPSTREAM_LOST_S,
)
from iotspec.contract.context import ContractContext, UartPeer
from iotspec.contract.core import Checker, Skip, check
from iotspec.profile import load_profile
from iotspec.uart.bridge import UartBridge
from iotspec.uart.frames import Ack, Cmd, Diag, Discarded, Event, State, Telemetry, encode_frame
from iotspec.uart.mapping import EVENT_CODE, REASON, STATUS

ROLE = "mcu-c-01"
STATE_WAIT_S = 10.0
LOST_MARGIN_S = 4.0
RESTORED_WAIT_S = 4.0
GW_RESTART_SETTLE_S = 0.3
"""相手役（gw）の再起動後の HEARTBEAT を対象が処理するまで、CMD を送らずに待つ時間。"""
CODE_BOOT = EVENT_CODE.to_uart("BOOT")
CODE_LOST = EVENT_CODE.to_uart("UPSTREAM_LOST")
CODE_RESTORED = EVENT_CODE.to_uart("UPSTREAM_RESTORED")
DONE = STATUS.to_uart("done")
REJECTED = STATUS.to_uart("rejected")
INVALID_ARG = REASON.to_uart("invalid_arg")
EXPIRED = REASON.to_uart("expired")
_cmd_ref = [0x4000]


def uart(ctx: ContractContext) -> UartPeer:
    if ctx.uart is None:
        raise Skip("仮想シリアルがない")
    return ctx.uart


def next_ref() -> int:
    _cmd_ref[0] = (_cmd_ref[0] + 1) % UART_SEQ_MODULO
    return _cmd_ref[0]


async def ready(ctx: ContractContext) -> UartPeer:
    """対象から STATE を受けるまで待つ（HEARTBEAT は送り続ける）。"""
    peer = uart(ctx)
    peer.start_heartbeat()
    if not ctx.options.get("ready"):
        got = await peer.wait_frame(lambda f: isinstance(f, State), STATE_WAIT_S)
        if got is None:
            peer.send(Cmd(peer.next_seq(Cmd.TYPE), next_ref(), UART_OP_GET_STATUS, 0))
            got = await peer.wait_frame(lambda f: isinstance(f, State), STATE_WAIT_S)
        if got is None:
            raise Skip(f"対象から STATE を {STATE_WAIT_S:g} 秒以内に受けられなかった")
        ctx.options["ready"] = True
    return peer


async def send_cmd(
    peer: UartPeer, op: int, ttl_s: int = 0, args: tuple[int, ...] = (), ref: int | None = None
) -> tuple[Cmd, float]:
    cmd = Cmd(peer.next_seq(Cmd.TYPE), next_ref() if ref is None else ref, op, ttl_s, args)
    sent_at = time.monotonic()
    peer.send(cmd)
    return cmd, sent_at


async def wait_ack(peer: UartPeer, cmd_ref: int, since: float) -> Ack | None:
    got = await peer.wait_frame(
        lambda f: isinstance(f, Ack) and f.cmd_ref == cmd_ref, UART_ACK_TIMEOUT_S, since=since
    )
    return got if isinstance(got, Ack) else None


async def fan_after(peer: UartPeer, since: float, timeout: float = 3.0) -> int | None:
    got = await peer.wait_frame(lambda f: isinstance(f, Telemetry), timeout, since=since)
    return got.fan_pm if isinstance(got, Telemetry) else None


@check(
    ROLE,
    "boot_order",
    "起動後の最初のフレームが STATE で、その次の EVENT が BOOT",
    order=5,
    needs_target_control=True,
)
async def boot_order(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    frames = [r.frame for r in peer.received if not isinstance(r.frame, Discarded)]
    c.expect(
        bool(frames) and isinstance(frames[0], State),
        "最初のフレームが STATE でない",
        expected="STATE",
        actual=type(frames[0]).__name__ if frames else None,
    )
    events = [f for f in frames if isinstance(f, Event)]
    c.expect(
        bool(events) and events[0].code == CODE_BOOT,
        "最初の EVENT が BOOT でない",
        expected=f"code {CODE_BOOT}",
        actual=events[0].code if events else None,
    )
    if events and frames:
        boot_at = frames.index(events[0])
        state_at = next((i for i, f in enumerate(frames) if isinstance(f, State)), len(frames))
        c.expect(state_at < boot_at, "BOOT が STATE より先に来た", expected="STATE → BOOT")


@check(
    ROLE,
    "boot_reset_reason",
    "BOOT の from が reset_reason（0〜6）で、to が 0（v0.2.2 #38）",
    order=6,
    needs_target_control=True,
)
async def boot_reset_reason(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    boots = [f for f in peer.frames(Event) if f.code == CODE_BOOT]
    if not boots:
        raise Skip("BOOT を受けていない")
    for boot in boots:
        c.expect(
            boot.from_state in UART_RESET_REASONS,
            "BOOT の from が reset_reason の値（0〜6）でない",
            ref=repr(boot),
            expected=f"0〜{max(UART_RESET_REASONS)}",
            actual=boot.from_state,
        )
        c.expect(boot.to_state == 0, "BOOT の to が 0 でない", ref=repr(boot), actual=boot.to_state)


@check(ROLE, "ack", "CMD に同じ cmd_ref の ACK（done）が2秒以内に返る", order=10)
async def ack(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    cmd, since = await send_cmd(peer, UART_OP_GET_STATUS)
    got = await wait_ack(peer, cmd.cmd_ref, since)
    if c.expect(
        got is not None,
        "ACK が返らない",
        ref=f"GET_STATUS cmd_ref={cmd.cmd_ref}",
        expected=f"{UART_ACK_TIMEOUT_S}秒以内",
    ):
        assert got is not None
        c.expect(
            got.status == 1,
            "GET_STATUS の ACK が done でない",
            ref=f"cmd_ref={cmd.cmd_ref}",
            expected=1,
            actual=got.status,
        )
    state = await peer.wait_frame(lambda f: isinstance(f, State), UART_ACK_TIMEOUT_S, since=since)
    c.expect(state is not None, "GET_STATUS に STATE が返らない", ref=f"cmd_ref={cmd.cmd_ref}")
    cmd, since = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, 30, (400,))
    got = await wait_ack(peer, cmd.cmd_ref, since)
    if c.expect(got is not None, "ACK が返らない", ref=f"SET_FAN_OVERRIDE cmd_ref={cmd.cmd_ref}"):
        assert got is not None
        c.expect(
            (got.status, got.applied) == (1, 400),
            "SET_FAN_OVERRIDE の ACK が done・applied 400 でない",
            ref=f"cmd_ref={cmd.cmd_ref}",
            expected=(1, 400),
            actual=(got.status, got.applied),
        )
    await send_cmd(peer, UART_OP_CLEAR_OVERRIDE)


@check(
    ROLE,
    "get_diag",
    "GET_DIAG に DIAG → ACK（done）の順で返る（v0.2.2 #37）",
    order=12,
)
async def get_diag(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    cmd, since = await send_cmd(peer, UART_OP_GET_DIAG)
    got = await wait_ack(peer, cmd.cmd_ref, since)
    if not c.expect(got is not None, "ACK が返らない", ref=f"GET_DIAG cmd_ref={cmd.cmd_ref}"):
        return
    assert got is not None
    c.expect(
        got.status == DONE,
        "GET_DIAG の ACK が done でない",
        ref=f"cmd_ref={cmd.cmd_ref}",
        expected=DONE,
        actual=got.status,
    )
    after = [r.frame for r in peer.received if r.at >= since and not isinstance(r.frame, Discarded)]
    ack_at = next(i for i, f in enumerate(after) if isinstance(f, Ack) and f.cmd_ref == cmd.cmd_ref)
    diags = [f for f in after[:ack_at] if isinstance(f, Diag)]
    c.expect(
        bool(diags),
        "GET_DIAG の ACK より前に DIAG が来ない",
        ref=f"cmd_ref={cmd.cmd_ref}",
        expected="DIAG → ACK",
        actual=[type(f).__name__ for f in after[: ack_at + 1]],
    )
    for diag in diags:
        c.expect(
            diag.reset_reason in UART_RESET_REASONS,
            "DIAG の reset_reason が 0〜6 でない",
            ref=repr(diag),
            actual=diag.reset_reason,
        )


@check(
    ROLE,
    "ttl_s_range",
    f"SET_FAN_OVERRIDE の ttl_s は {UART_TTL_MIN_S}〜{UART_TTL_MAX_S}。"
    "0 と 601 は rejected（invalid_arg）（v0.2.2 #40）",
    order=15,
)
async def ttl_s_range(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    for ttl_s, expected in (
        (UART_TTL_MIN_S - 1, (REJECTED, INVALID_ARG)),
        (UART_TTL_MAX_S + 1, (REJECTED, INVALID_ARG)),
        (UART_TTL_MAX_S, (DONE, 0)),
    ):
        cmd, since = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, ttl_s, (300,))
        got = await wait_ack(peer, cmd.cmd_ref, since)
        if not c.expect(got is not None, "ACK が返らない", ref=f"ttl_s={ttl_s}"):
            continue
        assert got is not None
        c.expect(
            (got.status, got.reason) == expected,
            "ttl_s の範囲の扱いが違う",
            ref=f"SET_FAN_OVERRIDE ttl_s={ttl_s} cmd_ref={cmd.cmd_ref}",
            expected=expected,
            actual=(got.status, got.reason),
        )
    await send_cmd(peer, UART_OP_CLEAR_OVERRIDE)


@check(
    ROLE,
    "duplicate_cmd_ref",
    "重複した cmd_ref には前回の ACK を返し、指令を実行し直さない",
    order=20,
)
async def duplicate_cmd_ref(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    first, since = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, 60, (700,))
    ack1 = await wait_ack(peer, first.cmd_ref, since)
    second, since2 = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, 60, (200,))
    await wait_ack(peer, second.cmd_ref, since2)
    _, since3 = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, 60, (700,), ref=first.cmd_ref)
    ack2 = await wait_ack(peer, first.cmd_ref, since3)
    if not c.expect(
        ack1 is not None and ack2 is not None, "ACK が返らない", ref=f"cmd_ref={first.cmd_ref}"
    ):
        return
    assert ack1 is not None and ack2 is not None
    fields1 = (ack1.status, ack1.reason, ack1.limited, ack1.applied)
    fields2 = (ack2.status, ack2.reason, ack2.limited, ack2.applied)
    c.expect(
        fields1 == fields2,
        "重複した cmd_ref への ACK が前回と違う",
        ref=f"cmd_ref={first.cmd_ref}",
        expected=fields1,
        actual=fields2,
    )
    fan = await fan_after(peer, since3 + UART_HEARTBEAT_PERIOD_S)
    c.expect(
        fan == 200,
        "重複した cmd_ref の指令を実行し直した（fan_pm が後の指令の値から変わった）",
        ref=f"cmd_ref={first.cmd_ref}",
        expected=200,
        actual=fan,
    )
    await send_cmd(peer, UART_OP_CLEAR_OVERRIDE)


@check(
    ROLE,
    "cmd_ref_after_gw_restart",
    "gw の HEARTBEAT の uptime_ms が減ったら（gw の再起動）、同じ cmd_ref でも新しい指令として"
    "実行する（v0.2.6 #57）",
    order=25,
)
async def cmd_ref_after_gw_restart(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    first, since = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, 60, (400,))
    if not c.expect(
        await wait_ack(peer, first.cmd_ref, since) is not None,
        "ACK が返らない",
        ref=f"cmd_ref={first.cmd_ref}",
    ):
        return
    # gw の再起動：uptime_ms と seq が 0 からになり、最初の CMD より前に HEARTBEAT を送る
    await peer.stop_heartbeat()
    peer.restart()
    peer.start_heartbeat()
    await asyncio.sleep(GW_RESTART_SETTLE_S)
    _, since2 = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, 60, (700,), ref=first.cmd_ref)
    ack = await wait_ack(peer, first.cmd_ref, since2)
    if c.expect(
        ack is not None, "gw の再起動後の指令に ACK が返らない", ref=f"cmd_ref={first.cmd_ref}"
    ):
        assert ack is not None
        c.expect(
            (ack.status, ack.applied) == (DONE, 700),
            "gw の再起動後も前の起動の cmd_ref として扱った（前回の ACK を返した）",
            ref=f"cmd_ref={first.cmd_ref}",
            expected=f"status={DONE} applied=700",
            actual=f"status={ack.status} applied={ack.applied}",
        )
    fan = await fan_after(peer, since2 + UART_HEARTBEAT_PERIOD_S)
    c.expect(
        fan == 700,
        "gw の再起動後の指令を実行しない（fan_pm が新しい指令の値にならない）",
        ref=f"cmd_ref={first.cmd_ref}",
        expected=700,
        actual=fan,
    )
    await send_cmd(peer, UART_OP_CLEAR_OVERRIDE)


@check(
    ROLE,
    "upstream_lost_restored",
    "上位の HEARTBEAT が10秒途絶えると手動指定を解除して UPSTREAM_LOST、戻ると新しいフレームで"
    "UPSTREAM_LOST を送り直してから UPSTREAM_RESTORED（v0.2.6 #54）",
    order=30,
)
async def upstream(ctx: ContractContext, c: Checker) -> None:
    peer = await ready(ctx)
    cmd, since = await send_cmd(peer, UART_OP_SET_FAN_OVERRIDE, 600, (900,))
    await wait_ack(peer, cmd.cmd_ref, since)
    await peer.stop_heartbeat()
    stopped = time.monotonic()
    lost = await peer.wait_frame(
        lambda f: isinstance(f, Event) and f.code == CODE_LOST,
        UART_UPSTREAM_LOST_S + LOST_MARGIN_S,
        since=stopped,
    )
    if c.expect(
        lost is not None,
        "HEARTBEAT の途絶で UPSTREAM_LOST が来ない",
        expected=f"{UART_UPSTREAM_LOST_S}秒後",
    ):
        fan = await fan_after(peer, time.monotonic())
        c.expect(
            fan is not None and fan != 900,
            "UPSTREAM_LOST のあとも手動指定（fan_pm 900）が残っている",
            expected="900 以外",
            actual=fan,
        )
    resumed = time.monotonic()
    peer.start_heartbeat()
    restored = await peer.wait_frame(
        lambda f: isinstance(f, Event) and f.code == CODE_RESTORED, RESTORED_WAIT_S, since=resumed
    )
    if not c.expect(
        restored is not None,
        "HEARTBEAT が戻っても UPSTREAM_RESTORED（EVENT code 8）が来ない",
        expected=f"{RESTORED_WAIT_S:g}秒以内",
    ):
        return
    # 断の間の LOST は届いていないかもしれないので、戻ったら LOST → RESTORED の順で送る（#54）
    events = [f for f in peer.frames(Event, since=resumed) if f.code in (CODE_LOST, CODE_RESTORED)]
    codes = [f.code for f in events]
    resent = codes.index(CODE_RESTORED) > 0 and codes[codes.index(CODE_RESTORED) - 1] == CODE_LOST
    if not c.expect(
        resent,
        "回復したあと UPSTREAM_LOST を送り直さずに UPSTREAM_RESTORED を送った",
        expected=f"code {CODE_LOST} → code {CODE_RESTORED}",
        actual=codes,
    ):
        return
    again = events[codes.index(CODE_RESTORED) - 1]
    if lost is not None and isinstance(lost, Event):
        c.expect(
            again.seq != lost.seq and again.uptime_ms >= lost.uptime_ms,
            "送り直した UPSTREAM_LOST が新しいフレーム（次の seq、今の uptime_ms）でない",
            ref=repr(again),
            expected=f"seq≠{lost.seq} uptime_ms≥{lost.uptime_ms}",
            actual=f"seq={again.seq} uptime_ms={again.uptime_ms}",
        )


@check(
    ROLE,
    "frame_encoding",
    "受けた全フレームが CRC・COBS・長さとも正しく、参照実装と同じバイト列に符号化される",
    order=90,
)
async def frame_encoding(ctx: ContractContext, c: Checker) -> None:
    peer = uart(ctx)
    c.expect(bool(peer.received), "フレームを1件も受けていない")
    for r in peer.received:
        if isinstance(r.frame, Discarded):
            c.fail(
                "壊れたフレームを受けた",
                ref=r.raw.hex(" "),
                expected="正しいフレーム",
                actual=f"{r.frame.reason}: {r.frame.detail}",
            )
            continue
        c.expect(
            encode_frame(r.frame) == r.raw,
            "参照実装の符号化と違うバイト列",
            ref=repr(r.frame),
            expected=encode_frame(r.frame).hex(" "),
            actual=r.raw.hex(" "),
        )


@check(ROLE, "no_expired", "ACK の reason に expired（4）を使わない（v0.2.2 #40）", order=90)
async def no_expired(ctx: ContractContext, c: Checker) -> None:
    peer = uart(ctx)
    acks = peer.frames(Ack)
    c.expect(bool(acks), "ACK を1件も受けていない")
    for ack in acks:
        c.expect(
            ack.reason != EXPIRED,
            "作品01が expired を返した",
            ref=repr(ack),
            expected="expired 以外",
            actual=ack.reason,
        )


@check(ROLE, "seq_per_type", "UART の seq がフレーム種別ごとの連番（#25）", order=90)
async def seq_per_type(ctx: ContractContext, c: Checker) -> None:
    peer = uart(ctx)
    last: dict[str, int] = {}
    boot: int | None = None
    for r in peer.received:
        f = r.frame
        if isinstance(f, Discarded):
            continue
        if isinstance(f, State) and boot is not None and f.boot_id != boot:
            last.clear()  # 再起動
        if isinstance(f, State):
            boot = f.boot_id
        name = type(f).__name__.upper()
        previous = last.get(name)
        last[name] = f.seq
        if previous is not None:
            c.expect(
                f.seq == (previous + 1) % UART_SEQ_MODULO,
                f"{name} の seq が連番でない",
                ref=repr(f),
                expected=(previous + 1) % UART_SEQ_MODULO,
                actual=f.seq,
            )


@check(
    ROLE,
    "converted_schema",
    "受けたフレームを参照実装で変換した電文が、すべて JSON Schema に適合する",
    order=90,
)
async def converted_schema(ctx: ContractContext, c: Checker) -> None:
    peer = uart(ctx)
    bridge = UartBridge(load_profile(ctx.device_id), SystemClock(), bridged_by=DEVICE_GW_01)
    for r in peer.received:
        if isinstance(r.frame, Discarded):
            continue
        result = bridge.receive(r.frame)
        c.expect(
            result.discarded in (None, "awaiting_state", "unknown_cmd_ref", "not_converted"),
            "変換できないフレーム",
            ref=repr(r.frame),
            expected="変換できる値",
            actual=f"{result.discarded}: {result.detail}",
        )
