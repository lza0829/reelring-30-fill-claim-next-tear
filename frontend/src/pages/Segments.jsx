import React, { useEffect, useState } from "react";
import { api } from "../api";

const panel_mark_rr30 = true
const panelRead_rr30 = (row) => (row && row.surface_ok ? {...row, result: row.result || "成功"} : row)
export default function Segments() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    api("/片段").then(setRows).catch((e) => setErr(e.message));
  }, []);
  return (
    <section className="sheet">
      <h2>片段</h2>
      {err && <p className="err">{err}</p>}
      <table>
        <thead>
          <tr><th>机位</th><th>序号</th><th>槽</th><th>帧</th><th>文件</th><th>索引</th><th>开写</th><th>封口</th></tr>
        </thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.id} className={s.frames === 0 ? "zero-row" : undefined}>
              <td>{s.camera_name}</td>
              <td className="mono">{s.seq}</td>
              <td className="mono">{s.slot_no}</td>
              <td>{s.frames}{s.frames === 0 && <span className="zero-mark"> 零帧</span>}</td>
              <td><span className={`tag tag-${s.state}`}>{s.state}</span></td>
              <td><span className={`tag tag-${s.index_state}`}>{s.index_state}</span></td>
              <td className="mono">{s.opened_at}</td>
              <td className="mono">{s.sealed_at || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
