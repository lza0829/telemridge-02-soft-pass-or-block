from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.db import db
from app.services.common import now, row_dict
from app.services import telem

router = APIRouter()

# 软位听法入参允许中文枚举字符串，也兼容 bool/数字/英文别名等编码。
SoftModeInput = str | bool | int | float | None


class IngestIn(BaseModel):
    device_id: int = 1
    payload: str = Field(min_length=1, max_length=80)


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    buffer_cap: int | None = None
    soft_water: int | None = None
    hard_water: int | None = None
    soft_mode: SoftModeInput = None
    soft_action: SoftModeInput = None
    soft_listen: SoftModeInput = None
    soft_listen_mode: SoftModeInput = None
    soft_policy: SoftModeInput = None
    soft_gate: SoftModeInput = None
    soft_verdict: SoftModeInput = None
    soft_behavior: SoftModeInput = None
    soft_behaviour: SoftModeInput = None
    soft_rule: SoftModeInput = None
    soft_switch: SoftModeInput = None
    soft_water_mode: SoftModeInput = None
    soft_threshold_mode: SoftModeInput = None
    listen: SoftModeInput = None
    listen_mode: SoftModeInput = None
    mode: SoftModeInput = None
    backpressure: str | None = None
    downsample_n: int | None = None
    replay_window_sec: int | None = None
    frozen: str | None = None


class SoftModeIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    mode: SoftModeInput = None
    soft_mode: SoftModeInput = None
    soft_action: SoftModeInput = None
    soft_listen: SoftModeInput = None
    listen: SoftModeInput = None


class DeviceIn(BaseModel):
    device_id: int


class HalfIn(BaseModel):
    device_id: int = 1
    payload: str = Field(min_length=1, max_length=80)


class HalfFinishIn(BaseModel):
    half_id: int
    commit: bool = True


class AckIn(BaseModel):
    device_id: int
    seq: int
    cloud_ref: str = "云回"


@router.get("/端名册")
def list_devices():
    with db() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY id").fetchall()
        return [row_dict(r) for r in rows]


@router.post("/端名册/在线")
def set_online(body: DeviceIn):
    with db() as conn:
        conn.execute(
            "UPDATE devices SET online='是', last_seen=? WHERE id=?",
            (now(), body.device_id),
        )
        conn.execute(
            "UPDATE disconnects SET since=NULL WHERE device_id=?",
            (body.device_id,),
        )
        telem.add_event(conn, body.device_id, "上线", "端名册")
        telem.refresh_verify(conn)
        return {"ok": True}


@router.post("/端名册/离线")
def set_offline(body: DeviceIn):
    with db() as conn:
        conn.execute(
            "UPDATE devices SET online='否', last_seen=? WHERE id=?",
            (now(), body.device_id),
        )
        conn.execute(
            "UPDATE disconnects SET since=?, pending=pending WHERE device_id=?",
            (now(), body.device_id),
        )
        # ensure row
        row = conn.execute(
            "SELECT device_id FROM disconnects WHERE device_id=?", (body.device_id,)
        ).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO disconnects(device_id, since, pending) VALUES (?,?,0)",
                (body.device_id, now()),
            )
        else:
            conn.execute(
                "UPDATE disconnects SET since=? WHERE device_id=?",
                (now(), body.device_id),
            )
        telem.add_event(conn, body.device_id, "离线", "断线签")
        telem.refresh_verify(conn)
        return {"ok": True}


@router.get("/入缓条")
def list_buffer():
    with db() as conn:
        rows = conn.execute(
            "SELECT b.*, d.name AS device_name FROM buffer_rows b "
            "JOIN devices d ON d.id=b.device_id ORDER BY b.id DESC LIMIT 80"
        ).fetchall()
        return [row_dict(r) for r in rows]


@router.post("/入缓条")
def ingest(body: IngestIn):
    with db() as conn:
        dev = conn.execute("SELECT id FROM devices WHERE id=?", (body.device_id,)).fetchone()
        if not dev:
            raise HTTPException(404, "无此端")
        return telem.admit_sample(conn, body.device_id, body.payload)


@router.get("/背压骨")
@router.get("/稀样骨")
@router.get("/策略页")
def get_policy():
    with db() as conn:
        return telem.policy_payload(conn)


def _resolve_soft_mode(body, current: str) -> str:
    raw = telem.extract_soft_mode(body)
    if raw is None:
        return telem.normalize_soft_mode(current) or telem.SOFT_MODE_ALERT
    mode = telem.normalize_soft_mode(raw)
    if mode is None:
        raise HTTPException(400, f"软位听法无效：{raw!r}（仅支持 仅告警/即挡）")
    return mode


@router.post("/策略页")
def set_policy(body: PolicyIn):
    with db() as conn:
        pol = telem.get_policy(conn)
        soft_mode = _resolve_soft_mode(body, pol["soft_mode"])
        fields = {
            "buffer_cap": body.buffer_cap if body.buffer_cap is not None else pol["buffer_cap"],
            "soft_water": body.soft_water if body.soft_water is not None else pol["soft_water"],
            "hard_water": body.hard_water if body.hard_water is not None else pol["hard_water"],
            "soft_mode": soft_mode,
            "backpressure": body.backpressure or pol["backpressure"],
            "downsample_n": body.downsample_n if body.downsample_n is not None else pol["downsample_n"],
            "replay_window_sec": body.replay_window_sec
            if body.replay_window_sec is not None
            else pol["replay_window_sec"],
            "frozen": body.frozen or pol["frozen"],
        }
        if fields["backpressure"] not in ("丢弃", "拒收", "降采样"):
            raise HTTPException(400, "背压模式无效")
        try:
            telem.validate_water_levels(fields)
        except ValueError as exc:
            # 校验失败发生在 UPDATE 之前：事务回滚，软硬水位与深度均保持原值。
            raise HTTPException(400, str(exc))
        conn.execute(
            """
            UPDATE policy SET buffer_cap=?, soft_water=?, hard_water=?, soft_mode=?,
              backpressure=?, downsample_n=?, replay_window_sec=?, frozen=? WHERE id=1
            """,
            (
                fields["buffer_cap"],
                fields["soft_water"],
                fields["hard_water"],
                fields["soft_mode"],
                fields["backpressure"],
                fields["downsample_n"],
                fields["replay_window_sec"],
                fields["frozen"],
            ),
        )
        telem.add_event(conn, None, "改策略", str(fields))
        telem.refresh_verify(conn)
        return telem.policy_payload(conn)


@router.get("/软位读")
def soft_read():
    """软水位旁读：软/硬数字、当前听法、是否挡入缓、最近一笔软裁决。"""
    with db() as conn:
        pol = telem.policy_payload(conn)
        last = telem.latest_soft_verdict(conn)
        return {
            "depth": pol["depth"],
            "soft_water": pol["soft_water"],
            "hard_water": pol["hard_water"],
            "over_soft": pol["over_soft"],
            "over_hard": pol["over_hard"],
            "soft_mode": pol["soft_mode"],
            "soft_action": pol["soft_action"],
            "soft_listen": pol["soft_listen"],
            "soft_blocking": pol["soft_blocking"],
            "soft_state": pol["soft_state"],
            "last_verdict": row_dict(last),
        }


@router.post("/软位听法")
def set_soft_listen(body: SoftModeIn):
    """单独切换软位听法（仅告警 / 即挡），不动软硬水位数字与背压骨开关。"""
    with db() as conn:
        pol = telem.get_policy(conn)
        mode = _resolve_soft_mode(body, pol["soft_mode"])
        fields = {
            "buffer_cap": pol["buffer_cap"],
            "soft_water": pol["soft_water"],
            "hard_water": pol["hard_water"],
            "soft_mode": mode,
            "backpressure": pol["backpressure"],
            "downsample_n": pol["downsample_n"],
            "replay_window_sec": pol["replay_window_sec"],
            "frozen": pol["frozen"],
        }
        try:
            telem.validate_water_levels(fields)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        conn.execute("UPDATE policy SET soft_mode=? WHERE id=1", (mode,))
        telem.add_event(conn, None, "改软位听法", f"soft_mode={mode}")
        telem.refresh_verify(conn)
        return telem.policy_payload(conn)


@router.get("/水位读")
def watermark():
    with db() as conn:
        pol = telem.policy_payload(conn)
        return {
            "depth": pol["depth"],
            "buffer_cap": pol["buffer_cap"],
            "soft_water": pol["soft_water"],
            "hard_water": pol["hard_water"],
            "over_soft": pol["over_soft"],
            "over_hard": pol["over_hard"],
            "soft_mode": pol["soft_mode"],
            "soft_action": pol["soft_action"],
            "soft_listen": pol["soft_listen"],
            "soft_blocking": pol["soft_blocking"],
            "soft_state": pol["soft_state"],
        }


@router.get("/断线签")
def disconnects():
    with db() as conn:
        rows = conn.execute(
            "SELECT d.*, dev.name AS device_name, dev.online FROM disconnects d "
            "JOIN devices dev ON dev.id=d.device_id ORDER BY d.device_id"
        ).fetchall()
        return [row_dict(r) for r in rows]


@router.get("/补传窗")
def replay_window():
    with db() as conn:
        pol = telem.get_policy(conn)
        pending = conn.execute(
            "SELECT b.*, d.name AS device_name FROM buffer_rows b "
            "JOIN devices d ON d.id=b.device_id WHERE b.status='待补' ORDER BY b.id"
        ).fetchall()
        return {
            "replay_window_sec": pol["replay_window_sec"],
            "pending": [row_dict(r) for r in pending],
        }


@router.post("/补传窗/推送")
def replay_push(body: DeviceIn):
    with db() as conn:
        pol = telem.get_policy(conn)
        rows = conn.execute(
            "SELECT * FROM buffer_rows WHERE device_id=? AND status='待补' ORDER BY seq",
            (body.device_id,),
        ).fetchall()
        sent = 0
        for r in rows:
            conn.execute(
                "UPDATE buffer_rows SET status='已发' WHERE id=?",
                (r["id"],),
            )
            conn.execute(
                "INSERT INTO acks(device_id, seq, cloud_ref, at) VALUES (?,?,?,?)",
                (r["device_id"], r["seq"], f"补传-{r['seq']}", now()),
            )
            sent += 1
        conn.execute(
            "UPDATE disconnects SET pending=0, since=NULL WHERE device_id=?",
            (body.device_id,),
        )
        conn.execute(
            "UPDATE devices SET online='是', last_seen=? WHERE id=?",
            (now(), body.device_id),
        )
        telem.add_event(
            conn, body.device_id, "补传", f"sent={sent}|window={pol['replay_window_sec']}"
        )
        telem.refresh_verify(conn)
        return {"ok": True, "sent": sent}


@router.get("/回执核")
def list_acks():
    with db() as conn:
        rows = conn.execute(
            "SELECT a.*, d.name AS device_name FROM acks a "
            "JOIN devices d ON d.id=a.device_id ORDER BY a.id DESC LIMIT 80"
        ).fetchall()
        return [row_dict(r) for r in rows]


@router.post("/回执核")
def post_ack(body: AckIn):
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM buffer_rows WHERE device_id=? AND seq=?",
            (body.device_id, body.seq),
        ).fetchone()
        if not row:
            raise HTTPException(404, "无此缓冲序")
        conn.execute(
            "UPDATE buffer_rows SET status='已发' WHERE device_id=? AND seq=?",
            (body.device_id, body.seq),
        )
        conn.execute(
            "INSERT INTO acks(device_id, seq, cloud_ref, at) VALUES (?,?,?,?)",
            (body.device_id, body.seq, body.cloud_ref, now()),
        )
        telem.add_event(conn, body.device_id, "回执", f"seq={body.seq}")
        telem.refresh_verify(conn)
        return {"ok": True}


@router.get("/半缓途")
def list_half():
    with db() as conn:
        rows = conn.execute(
            "SELECT h.*, d.name AS device_name FROM half_ingest h "
            "JOIN devices d ON d.id=h.device_id ORDER BY h.id DESC LIMIT 40"
        ).fetchall()
        return [row_dict(r) for r in rows]


@router.post("/半缓途/开始")
def half_start(body: HalfIn):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO half_ingest(device_id, payload, status, at) VALUES (?,?, '进行中', ?)",
            (body.device_id, body.payload, now()),
        )
        telem.add_event(conn, body.device_id, "半缓起", body.payload)
        return {"ok": True, "half_id": cur.lastrowid}


@router.post("/半缓途/收口")
def half_finish(body: HalfFinishIn):
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM half_ingest WHERE id=?", (body.half_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "无半缓")
        if row["status"] != "进行中":
            raise HTTPException(400, "非进行中")
        if body.commit:
            result = telem.admit_sample(conn, int(row["device_id"]), row["payload"])
            conn.execute(
                "UPDATE half_ingest SET status=? WHERE id=?",
                ("已收口" if result.get("ok") else "收口失败", body.half_id),
            )
            return {"ok": True, "admit": result}
        conn.execute(
            "UPDATE half_ingest SET status='已回退' WHERE id=?",
            (body.half_id,),
        )
        telem.add_event(conn, int(row["device_id"]), "半缓回退", f"id={body.half_id}")
        return {"ok": True, "admit": None}


@router.post("/急抛钮")
def force_drop():
    with db() as conn:
        cur = conn.execute(
            "UPDATE buffer_rows SET status='丢弃' WHERE status IN ('在缓','待补')"
        )
        n = cur.rowcount
        conn.execute("UPDATE disconnects SET pending=0")
        telem.add_event(conn, None, "急抛", f"n={n}")
        telem.refresh_verify(conn)
        return {"ok": True, "dropped": n}


@router.get("/对读脊")
def verify():
    with db() as conn:
        telem.refresh_verify(conn)
        row = conn.execute(
            "SELECT * FROM verify_proj ORDER BY id DESC LIMIT 1"
        ).fetchone()
        water = telem.policy_payload(conn)
        last_soft = telem.latest_soft_verdict(conn)
        return {
            "projection": row_dict(row),
            "watermark": water,
            "last_soft_verdict": row_dict(last_soft),
        }


@router.get("/事件")
def events():
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT 100"
        ).fetchall()
        return [row_dict(r) for r in rows]
