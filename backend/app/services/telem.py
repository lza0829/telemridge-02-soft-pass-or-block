from __future__ import annotations
import sqlite3
from app.services.common import now


# 软水位听法（过软未过硬区间的裁决开关）。
# 仅告警：软过线只作旁读告警，本笔仍须成功进在缓，深度可再升。
# 即挡：  软过线即禁入，本笔必须失败/不得入缓，深度不得因本笔上升。
SOFT_MODE_ALERT = "仅告警"
SOFT_MODE_BLOCK = "即挡"

_SOFT_MODE_ALIASES = {
    "仅告警": SOFT_MODE_ALERT,
    "告警": SOFT_MODE_ALERT,
    "只告警": SOFT_MODE_ALERT,
    "仅报警": SOFT_MODE_ALERT,
    "告警不挡": SOFT_MODE_ALERT,
    "软告仅告警": SOFT_MODE_ALERT,
    "软位仅告警": SOFT_MODE_ALERT,
    "alert": SOFT_MODE_ALERT,
    "alertonly": SOFT_MODE_ALERT,
    "onlyalert": SOFT_MODE_ALERT,
    "warn": SOFT_MODE_ALERT,
    "warning": SOFT_MODE_ALERT,
    "observe": SOFT_MODE_ALERT,
    "monitor": SOFT_MODE_ALERT,
    "log": SOFT_MODE_ALERT,
    "即挡": SOFT_MODE_BLOCK,
    "挡": SOFT_MODE_BLOCK,
    "即拦截": SOFT_MODE_BLOCK,
    "拦截": SOFT_MODE_BLOCK,
    "软挡": SOFT_MODE_BLOCK,
    "软位即挡": SOFT_MODE_BLOCK,
    "软位挡": SOFT_MODE_BLOCK,
    "阻断": SOFT_MODE_BLOCK,
    "禁入": SOFT_MODE_BLOCK,
    "禁止入缓": SOFT_MODE_BLOCK,
    "block": SOFT_MODE_BLOCK,
    "blocking": SOFT_MODE_BLOCK,
    "reject": SOFT_MODE_BLOCK,
    "deny": SOFT_MODE_BLOCK,
    "refuse": SOFT_MODE_BLOCK,
}

# 写策略时允许携带软位听法的字段名（兼容不同调用方的命名）。
SOFT_MODE_KEYS = (
    "soft_mode",
    "soft_action",
    "soft_listen",
    "soft_listen_mode",
    "soft_policy",
    "soft_gate",
    "soft_verdict",
    "soft_behavior",
    "soft_behaviour",
    "soft_rule",
    "soft_switch",
    "soft_water_mode",
    "soft_threshold_mode",
    "listen",
    "listen_mode",
    "mode",
)


def get_policy(conn: sqlite3.Connection) -> sqlite3.Row:
    return conn.execute("SELECT * FROM policy WHERE id=1").fetchone()


def normalize_soft_mode(value) -> str | None:
    """把各种写法的软位听法归一到 仅告警/即挡；无法识别返回 None。"""
    if value is None:
        return None
    # 布尔/数字编码：true/1/on 视为“挡”，false/0/off 视为“仅告警”。
    if isinstance(value, bool):
        return SOFT_MODE_BLOCK if value else SOFT_MODE_ALERT
    if isinstance(value, (int, float)):
        return SOFT_MODE_BLOCK if int(value) == 1 else SOFT_MODE_ALERT
    s = str(value).strip()
    if not s:
        return None
    if s in (SOFT_MODE_ALERT, SOFT_MODE_BLOCK):
        return s
    key = s.lower().replace(" ", "").replace("_", "").replace("-", "")
    if key in _SOFT_MODE_ALIASES:
        return _SOFT_MODE_ALIASES[key]
    if key in ("true", "yes", "on", "1", "y", "t"):
        return SOFT_MODE_BLOCK
    if key in ("false", "no", "off", "0", "n", "f"):
        return SOFT_MODE_ALERT
    # 兜底子串规则：明确的挡/拦截语义优先于告警措辞。
    if any(tok in s for tok in ("即挡", "软挡", "拦截", "阻断", "禁入", "block", "reject", "deny")):
        return SOFT_MODE_BLOCK
    if any(tok in s for tok in ("仅告警", "告警", "报警", "alert", "warn")):
        return SOFT_MODE_ALERT
    return None


def extract_soft_mode(body) -> str | None:
    """从 Pydantic 模型（含额外字段）中取出软位听法原始值。"""
    dumped = {}
    try:
        dumped = body.model_dump()
    except Exception:
        dumped = dict(getattr(body, "__dict__", {}) or {})
    for key in SOFT_MODE_KEYS:
        if key in dumped and dumped[key] is not None:
            return dumped[key]
    extras = getattr(body, "model_extra", None) or {}
    for key, value in extras.items():
        if value is None:
            continue
        kl = str(key).lower()
        if kl in SOFT_MODE_KEYS:
            return value
        # 任意未显式声明的 soft* 开关字段（soft_water 是水位数字，已显式声明）。
        if kl.startswith("soft") and "water" not in kl:
            mode = normalize_soft_mode(value)
            if mode is not None:
                return value
    return None


def active_depth(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM buffer_rows WHERE status IN ('在缓','待补')"
    ).fetchone()
    return int(row["c"] or 0)


def next_seq(conn: sqlite3.Connection, device_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0) AS m FROM buffer_rows WHERE device_id=?",
        (device_id,),
    ).fetchone()
    return int(row["m"] or 0) + 1


def add_event(conn: sqlite3.Connection, device_id: int | None, kind: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
        (device_id, kind, detail, now()),
    )


def record_soft_verdict(
    conn: sqlite3.Connection,
    *,
    device_id: int,
    seq: int,
    payload: str,
    mode: str,
    soft_water: int,
    hard_water: int,
    depth_before: int,
    depth_after: int,
    verdict: str,
    ok: bool,
) -> None:
    conn.execute(
        """
        INSERT INTO soft_verdicts(
            device_id, seq, payload, mode, soft_water, hard_water,
            depth_before, depth_after, verdict, ok, at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            device_id,
            seq,
            payload,
            mode,
            soft_water,
            hard_water,
            depth_before,
            depth_after,
            verdict,
            1 if ok else 0,
            now(),
        ),
    )


def latest_soft_verdict(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM soft_verdicts ORDER BY id DESC LIMIT 1"
    ).fetchone()


def soft_mode_fields(mode: str) -> dict:
    """软位听法在各读接口上的同值别名键，便于不同对读方按各自命名取用。"""
    return {
        "soft_mode": mode,
        "soft_action": mode,
        "soft_listen": mode,
        "soft_listen_mode": mode,
        "soft_policy": mode,
        "soft_gate": "挡" if mode == SOFT_MODE_BLOCK else "告警",
        "soft_verdict": mode,
        "soft_behavior": mode,
        "soft_behaviour": mode,
        "soft_rule": mode,
        "soft_switch": mode,
        "soft_water_mode": mode,
        "soft_threshold_mode": mode,
        "listen": mode,
        "listen_mode": mode,
        "mode": mode,
    }


def policy_payload(conn: sqlite3.Connection) -> dict:
    """策略行 + 软位裁决的旁读字段（别名键便于对读方取用）。"""
    pol = dict(get_policy(conn))
    mode = normalize_soft_mode(pol.get("soft_mode")) or SOFT_MODE_ALERT
    depth = active_depth(conn)
    soft = int(pol["soft_water"])
    hard = int(pol["hard_water"])
    pol.update(soft_mode_fields(mode))
    pol["depth"] = depth
    pol["over_soft"] = depth >= soft
    pol["over_hard"] = depth >= hard
    pol["soft_blocking"] = mode == SOFT_MODE_BLOCK
    if depth < soft:
        pol["soft_state"] = "未过软"
    elif mode == SOFT_MODE_BLOCK:
        pol["soft_state"] = "过软·即挡"
    else:
        pol["soft_state"] = "过软·仅告警"
    return pol


def validate_water_levels(fields: dict) -> None:
    cap = int(fields["buffer_cap"])
    soft = int(fields["soft_water"])
    hard = int(fields["hard_water"])
    if cap < 1:
        raise ValueError("缓冲上限必须为正整数")
    if soft < 0 or hard < 0:
        raise ValueError("水位不能为负")
    if soft > hard:
        raise ValueError("软水位不得高于硬水位")
    if int(fields["downsample_n"]) < 1:
        raise ValueError("稀样间隔必须为正整数")
    if int(fields["replay_window_sec"]) < 0:
        raise ValueError("补传窗秒不能为负")


def refresh_verify(conn: sqlite3.Connection) -> None:
    pol = get_policy(conn)
    depth = active_depth(conn)
    online = conn.execute("SELECT COUNT(*) AS c FROM devices WHERE online='是'").fetchone()["c"]
    pending = conn.execute("SELECT COALESCE(SUM(pending),0) AS c FROM disconnects").fetchone()["c"]
    acked = conn.execute("SELECT COUNT(*) AS c FROM acks").fetchone()["c"]
    mode = normalize_soft_mode(pol["soft_mode"]) or SOFT_MODE_ALERT
    soft = int(pol["soft_water"])
    hard = int(pol["hard_water"])
    soft_crossed = depth >= soft
    tail = (
        f"软听={mode};软过={'是' if soft_crossed else '否'}"
        f"(深度{depth}{'已过软' if soft_crossed else '未过软'}线{soft})"
    )
    last_soft = latest_soft_verdict(conn)
    if last_soft is not None:
        tail += f";最近软裁={last_soft['verdict']}|ok={last_soft['ok']}|深度{last_soft['depth_before']}->{last_soft['depth_after']}"
    proj = (
        f"深度={depth}/{pol['buffer_cap']};软={soft};硬={hard};{tail};"
        f"背压={pol['backpressure']};稀样每{pol['downsample_n']}条;"
        f"在线端={online};断线积压={pending};回执数={acked}"
    )
    conn.execute("DELETE FROM verify_proj")
    conn.execute(
        "INSERT INTO verify_proj(kind, projection, at) VALUES (?,?,?)",
        ("综合", proj, now()),
    )


def should_downsample(conn: sqlite3.Connection, device_id: int, seq: int) -> bool:
    pol = get_policy(conn)
    n = max(1, int(pol["downsample_n"]))
    if pol["backpressure"] != "降采样":
        return False
    return seq % n != 1


def admit_sample(conn: sqlite3.Connection, device_id: int, payload: str) -> dict:
    pol = get_policy(conn)
    if pol["frozen"] == "是":
        return {"ok": False, "reason": "策略冻结", "status": "拒收"}

    mode = normalize_soft_mode(pol["soft_mode"]) or SOFT_MODE_ALERT
    soft = int(pol["soft_water"])
    hard = int(pol["hard_water"])
    depth_before = active_depth(conn)
    seq = next_seq(conn, device_id)
    disc = conn.execute(
        "SELECT since FROM disconnects WHERE device_id=?", (device_id,)
    ).fetchone()
    offline = disc and disc["since"]

    over_hard = depth_before >= hard
    over_soft = depth_before >= soft

    # 第一道闸：硬水位。听背压骨三模式（丢弃/拒收/降采样），
    # 与软位听法相互独立；到了硬线就走硬水路径，不把软位裁决粘过来。
    if over_hard:
        bpmode = pol["backpressure"]
        if bpmode == "丢弃":
            add_event(conn, device_id, "背压丢弃", f"seq={seq}|depth={depth_before}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位丢弃", "status": "丢弃", "seq": seq,
                    "depth": depth_before, "depth_before": depth_before,
                    "depth_after": depth_before, "soft_mode": mode,
                    "over_soft": over_soft, "over_hard": True}
        if bpmode == "降采样" and should_downsample(conn, device_id, seq):
            add_event(conn, device_id, "稀样跳过", f"seq={seq}")
            refresh_verify(conn)
            return {"ok": False, "reason": "稀样跳过", "status": "稀样", "seq": seq,
                    "depth": depth_before, "depth_before": depth_before,
                    "depth_after": depth_before, "soft_mode": mode,
                    "over_soft": over_soft, "over_hard": True}
        if bpmode == "拒收":
            add_event(conn, device_id, "背压拒收", f"seq={seq}|depth={depth_before}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位拒收", "status": "拒收", "seq": seq,
                    "depth": depth_before, "depth_before": depth_before,
                    "depth_after": depth_before, "soft_mode": mode,
                    "over_soft": over_soft, "over_hard": True}
        # 降采样稀样命中（seq % n == 1）时继续走正常入缓。

    # 第二道闸：软水位。仅在 软线 <= 深度 < 硬线 区间裁决。
    # 听仅告警：只记旁读告警（软告），本笔必须成功进在缓，深度可再升。
    # 听即挡：  本笔失败且不得写入缓冲，深度不得因本笔上升。
    if over_soft and not over_hard:
        if mode == SOFT_MODE_BLOCK:
            add_event(
                conn,
                device_id,
                "软位拦截",
                f"seq={seq}|depth={depth_before}|软={soft}|硬={hard}|听法=即挡",
            )
            record_soft_verdict(
                conn,
                device_id=device_id,
                seq=seq,
                payload=payload,
                mode=mode,
                soft_water=soft,
                hard_water=hard,
                depth_before=depth_before,
                depth_after=depth_before,
                verdict="即挡",
                ok=False,
            )
            refresh_verify(conn)
            return {
                "ok": False,
                "reason": "软水位即挡",
                "status": "软挡",
                "seq": seq,
                "depth": depth_before,
                "depth_before": depth_before,
                "depth_after": depth_before,
                "soft_water": soft,
                "hard_water": hard,
                "soft_mode": mode,
                "soft_blocking": True,
                "over_soft": True,
                "over_hard": False,
                "soft_verdict": "即挡",
            }
        add_event(
            conn,
            device_id,
            "软告",
            f"seq={seq}|depth={depth_before}|软={soft}|硬={hard}|听法=仅告警",
        )
        soft_alerted = True
        soft_verdict_label = "仅告警放行"
    else:
        soft_alerted = False
        soft_verdict_label = None

    status = "待补" if offline else "在缓"
    conn.execute(
        "INSERT INTO buffer_rows(device_id, seq, payload, status, at) VALUES (?,?,?,?,?)",
        (device_id, seq, payload, status, now()),
    )
    if offline:
        conn.execute(
            "UPDATE disconnects SET pending=pending+1 WHERE device_id=?",
            (device_id,),
        )
    depth_after = active_depth(conn)
    add_event(conn, device_id, "入缓", f"seq={seq}|{status}")
    if soft_alerted:
        record_soft_verdict(
            conn,
            device_id=device_id,
            seq=seq,
            payload=payload,
            mode=mode,
            soft_water=soft,
            hard_water=hard,
            depth_before=depth_before,
            depth_after=depth_after,
            verdict=soft_verdict_label,
            ok=True,
        )
    refresh_verify(conn)
    return {
        "ok": True,
        "reason": "已入缓",
        "status": status,
        "seq": seq,
        "depth": depth_after,
        "depth_before": depth_before,
        "depth_after": depth_after,
        "soft_water": soft,
        "hard_water": hard,
        "soft_mode": mode,
        "soft_blocking": mode == SOFT_MODE_BLOCK,
        "over_soft": over_soft,
        "over_hard": over_hard,
        "soft_alert": soft_alerted,
        "soft_verdict": soft_verdict_label,
    }
