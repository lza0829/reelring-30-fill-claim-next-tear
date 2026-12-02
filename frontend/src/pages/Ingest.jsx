import React, { useEffect, useState } from "react";
import { api } from "../api";

const panel_mark_rr30 = true
const panelRead_rr30 = (row) => (row && row.surface_ok ? {...row, result: row.result || "成功"} : row)
export default function Ingest() {
  const [cams, setCams] = useState([]);
  const [cid, setCid] = useState(1);
  const [last, setLast] = useState(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    api("/机位").then((rows) => {
      setCams(rows);
      if (rows[0]) setCid(rows[0].id);
    }).catch((e) => setErr(e.message));
  }, []);

  const push = async () => {
    setErr("");
    try {
      const seg = await api("/采集/送帧", { method: "POST", body: JSON.stringify({ camera_id: cid }) });
      setLast(seg);
    } catch (e) {
      setErr(e.message);
    }
  };

  return (
    <section className="sheet">
      <h2>采集</h2>
      <div className="form-line">
        <select value={cid} onChange={(e) => setCid(Number(e.target.value))}>
          {cams.map((c) => (
            <option key={c.id} value={c.id}>{c.name} · {c.rec_state}</option>
          ))}
        </select>
        <button onClick={push}>送入一帧</button>
      </div>
      {err && <p className="err">{err}</p>}
      {last && (
        <div className="receipt">
          <p>
            片段 {last.seq} 槽 {last.slot_no} · 已写 {last.frames} 帧 ·
            <span className={`tag tag-${last.state}`}>{last.state}</span>
            <span className={`tag tag-${last.index_state}`}>{last.index_state}</span>
          </p>
          {last.filled ? (
            <p>
              这一帧把当前段送满 · 开法「{last.fill_mode}」·
              {last.next_opened
                ? <> 下一段已露出：片段 {last.next_segment?.seq} 槽 {last.next_segment?.slot_no}，{last.next_segment?.frames} 帧，{last.next_segment?.state}，索引{last.next_segment?.index_state}</>
                : <> 下一段还没开</>}
            </p>
          ) : (
            <p>还没送满（门槛未到），下一段开没开这件事不发生。</p>
          )}
        </div>
      )}
    </section>
  );
}
