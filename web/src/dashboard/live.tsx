// 「即時偵測」頁：把 ml/realtime.py 原本的 matplotlib 視窗搬進儀表板，並可以用按鈕啟動／停止偵測
// 偵測本身仍是另一個程式（網頁當掉不影響跌倒警報）；這頁每 0.5 秒讀一次它寫的畫面
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "../shared/Icon";
import { api, post, type DetectMode, type DetectStatus, type LiveFrame, type Phase } from "./api";
import { Pill } from "./parts";


const PH: Record<Phase | "off" | "starting", { word: string; tone: string; say: string }> = {
  off: { word: "未啟動", tone: "off", say: "選好模式後按「開始偵測」。偵測是另一個程式，這個網頁關掉也不會中斷。" },
  starting: { word: "啟動中", tone: "cal", say: "正在開啟偵測程式、載入模型…" },
  waiting: { word: "等資料", tone: "cal", say: "偵測程式已啟動，正在等接收板 B 送來的 WiFi 訊號。" },
  calibrating: { word: "校正中", tone: "cal", say: "先記下「沒人」時的訊號當基準，請保持現場沒人。" },
  ok: { word: "監測中", tone: "ok", say: "訊號正常，跌倒會在倒下後約 8 秒發出警報。" },
  degraded: { word: "品質下降", tone: "warn", say: "訊號品質變差，仍在判斷，但準確度可能下降。" },
  unavailable: { word: "看不清", tone: "unav", say: "訊號不夠清楚，暫停判斷、這段時間不發跌倒警報；持續 10 秒會通知家人。" },
  alarm: { word: "跌倒？", tone: "alarm", say: "偵測到疑似跌倒，已發出警報。請馬上確認現場。" },
};

/* ---------- 熱圖：和「沒人基準」的差異。深夜底、極光綠＝變強、極光藍紫＝變弱 ---------- */
function Heat({ heat }: { heat: number[][] | null | undefined }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current; if (!c) return;
    const g = c.getContext("2d")!;
    const rows = heat?.length || 57, cols = heat?.[0]?.length || 150;
    if (c.width !== cols || c.height !== rows) { c.width = cols; c.height = rows; }
    const img = g.createImageData(cols, rows), d = img.data;
    const base = [12, 21, 37], pos = [124, 224, 195], neg = [169, 184, 255];
    for (let r = 0; r < rows; r++) for (let x = 0; x < cols; x++) {
      const v = heat ? heat[r][x] : 0, t = Math.max(-1, Math.min(1, v / 25)), a = Math.pow(Math.abs(t), 0.75), to = t >= 0 ? pos : neg;
      const i = ((rows - 1 - r) * cols + x) * 4;               // 子載波 0 在最下面（和原本視窗一樣）
      d[i] = base[0] + (to[0] - base[0]) * a; d[i + 1] = base[1] + (to[1] - base[1]) * a; d[i + 2] = base[2] + (to[2] - base[2]) * a; d[i + 3] = 255;
    }
    g.putImageData(img, 0, 0);
  }, [heat]);
  return <canvas ref={ref} className="lv-heat" role="img" aria-label="WiFi 訊號熱圖：114 個子載波、最近 30 秒和沒人時的差異" />;
}

/* ---------- 動作指數（÷ 沒人基準，對數軸）、候選門檻、候選點 ---------- */
function MiChart({ fr }: { fr: LiveFrame }) {
  const ref = useRef<SVGSVGElement>(null);
  const [W, setW] = useState(800);
  useLayoutEffect(() => {
    const el = ref.current!;
    const m = () => setW(Math.max(Math.round(el.getBoundingClientRect().width) || 800, 280));
    m(); const ro = new ResizeObserver(m); ro.observe(el); return () => ro.disconnect();
  }, []);
  const H = 230, L = 40, R = 12, T = 12, B = 28, span = fr.span || 30;
  const X = (t: number) => L + ((t + span) / span) * (W - L - R);
  const lo = Math.log10(0.3), hi = Math.log10(60);
  const Y = (v: number) => T + (1 - (Math.log10(Math.max(0.3, Math.min(60, v))) - lo) / (hi - lo)) * (H - T - B);
  const pts = fr.mi || [];
  const line = pts.map(([t, v], i) => `${i ? "L" : "M"}${X(t).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  const area = pts.length ? `${line}L${X(pts[pts.length - 1][0]).toFixed(1)},${H - B}L${X(pts[0][0]).toFixed(1)},${H - B}Z` : "";
  const k = fr.k ?? 3.5;
  return (
    <svg ref={ref} className="lv-mi" viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label={`動作指數，候選門檻 ${k} 倍`}>
      <defs><linearGradient id="mig" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#7ce0c3" stopOpacity=".35" /><stop offset="1" stopColor="#7ce0c3" stopOpacity="0" /></linearGradient></defs>
      {[0.3, 1, 3, 10, 30].map((v) => <g key={v}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} className="gl" /><text x={L - 8} y={Y(v) + 4} textAnchor="end" className="ax">{v}×</text></g>)}
      {[-30, -20, -10, 0].filter((t) => t >= -span).map((t) => <text key={t} x={X(t)} y={H - 8} textAnchor={t === 0 ? "end" : "middle"} className="ax">{t === 0 ? "現在" : `${t} 秒`}</text>)}
      <line x1={L} x2={W - R} y1={Y(1)} y2={Y(1)} className="base" />
      {area && <path d={area} fill="url(#mig)" />}
      {line && <path d={line} className="ln" />}
      <line x1={L} x2={W - R} y1={Y(k)} y2={Y(k)} className="thr" />
      <text x={W - R - 4} y={Y(k) - 6} textAnchor="end" className="thr-t">候選門檻 {k}×</text>
      {(fr.cands || []).map(([t, v, p, a], i) => (
        <g key={i} data-tip={`${a ? "跌倒警報" : "判斷過、不是跌倒"}｜P(跌倒) ${(p * 100).toFixed(0)}%`}>
          {a && <circle cx={X(t)} cy={Y(v)} r="12" className="ring" />}
          <circle cx={X(t)} cy={Y(v)} r="6" className={a ? "dot alarm" : "dot"} />
        </g>
      ))}
    </svg>
  );
}

/* ---------- 啟動／停止 ---------- */
function Controls({ det, reload }: { det: DetectStatus; reload: () => void }) {
  const [mode, setMode] = useState<DetectMode>(det.has_table_model ? "table" : "replay");
  const [file, setFile] = useState(""), [from, setFrom] = useState(0), [speed, setSpeed] = useState(1);
  const [calib, setCalib] = useState<number | "">(""), [rule, setRule] = useState(false), [quiet, setQuiet] = useState(false);
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  // 每個重播檔的建議開始秒數與說明由 app/detector.py 的 REPLAY_NOTES 提供（改說明不用重新建置網頁）
  const fromOf = (f: string) => det.file_notes?.[f]?.from_sec ?? 0;
  useEffect(() => { if (!file && det.files.length) { setFile(det.files[0]); setFrom(fromOf(det.files[0])); } }, [det.files, file]);
  useEffect(() => { if (det.has_table_model) setMode("table"); }, [det.has_table_model]);
  const need = (m: DetectMode) => (m === "bathroom" && !det.has_model) || (m === "table" && !det.has_table_model);
  const go = async (path: string, body: object) => {
    setBusy(true); setErr("");
    try { await post(path, body); } catch (e) { setErr(String((e as Error).message || e)); }
    setBusy(false); reload();
  };
  const start = () => go("/api/detect/start", { mode, file, from_sec: from, speed, calib_sec: calib || undefined, booth_rule: rule, no_voice: quiet });
  if (det.running) return (
    <div className="lv-ctl">
      <Pill kind="ok">執行中</Pill>
      <p className="lv-run">{det.opts?.label}</p>
      {det.started && <p className="lv-dim">開始於 {new Date(det.started * 1000).toLocaleTimeString("zh-TW", { hour12: false })}</p>}
      <div className="actrow"><button className="btn ghost" disabled={busy} onClick={() => go("/api/detect/stop", {})}>{busy ? "停止中…" : "停止偵測"}</button></div>
      {err && <p className="msg err">{err}</p>}
    </div>
  );
  if (det.external) return (
    <div className="lv-ctl">
      <Pill kind="ok">外部程式執行中</Pill>
      <p className="lv-dim">偵測是從別的地方開的（例如 demo_launcher 的視窗）。這頁照樣顯示畫面；要停止請到那個視窗按 Ctrl+C。</p>
    </div>
  );
  return (
    <div className="lv-ctl">
      <div className="provs one" role="radiogroup" aria-label="偵測模式">
        {(["table", "replay", "booth", "bathroom"] as DetectMode[]).filter((m) => det.modes[m] && (m !== "table" || det.has_table_model)).map((m) => (
          <label className={`prov${need(m) ? " dis" : ""}`} key={m}>
            <input type="radio" name="dmode" checked={mode === m} disabled={need(m)} onChange={() => setMode(m)} />
            <span><b>{det.modes[m]}</b><small>{
              m === "table" ? (det.has_table_model ? "接上板子 B，A、B 放在桌子兩端。開始後先校正（現場要沒人），之後在桌子前面跌倒會警報" : "還沒有桌子擺位模型")
                : m === "replay" ? "不用接板子：把錄好的 WiFi 訊號照時間播放（展示、預演用）"
                : m === "booth" ? "接上板子 B。大廳環境和浴室不同，改用現場校正＋規則"
                  : det.has_model ? "接上板子 B。用初賽凍結的隨機森林模型" : "這台電腦沒有模型檔，只能在開發機使用"}</small></span>
          </label>
        ))}
      </div>
      {mode === "replay" && (det.files.length ? <>
        <label className="field"><span>重播檔（data/replay/、data/raw/）</span>
          <select value={file} onChange={(e) => { setFile(e.target.value); setFrom(fromOf(e.target.value)); }}>
            {det.files.map((f) => <option key={f} value={f}>{det.file_notes?.[f] ? `${det.file_notes[f].note}｜${f}` : f}</option>)}
          </select></label>
        <div className="lv-row">
          <label className="field"><span>從第幾秒開始</span><input type="number" min={0} step={1} value={from} onChange={(e) => setFrom(Number(e.target.value))} /></label>
          <label className="field"><span>倍速</span><select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>{[1, 2, 4].map((s) => <option key={s} value={s}>{s}×</option>)}</select></label>
        </div>
        <label className="lv-check"><input type="checkbox" checked={rule || !det.has_model} disabled={!det.has_model} onChange={(e) => setRule(e.target.checked)} />
          用展場規則判斷{!det.has_model && "（這台電腦沒有模型，只能用規則）"}</label>
      </> : <p className="lv-dim">data/raw/ 底下沒有錄好的 csv。請在開發機使用，或改用實機模式。</p>)}
      <details className="lv-more"><summary>進階</summary>
        <label className="field"><span>校正秒數</span><input type="number" min={10} max={120} placeholder={mode === "booth" || mode === "table" ? "25（現場預設）" : "60（預設）"} value={calib}
          onChange={(e) => setCalib(e.target.value === "" ? "" : Number(e.target.value))} /><small>校正時現場要沒人；展場人多可縮短到 20～30 秒</small></label>
        <label className="lv-check"><input type="checkbox" checked={quiet} onChange={(e) => setQuiet(e.target.checked)} />警報時不要出聲（Mac 語音）</label>
      </details>
      <div className="actrow">
        <button className="btn" disabled={busy || need(mode) || (mode === "replay" && !file)} onClick={start}><Icon name="signal" />{busy ? "啟動中…" : "開始偵測"}</button>
        {det.exit != null && det.exit !== 0 && <span className="msg err">上次結束代碼 {det.exit}（看下方紀錄）</span>}
      </div>
      {err && <p className="msg err">{err}</p>}
    </div>
  );
}

export function LivePage() {
  const [fr, setFr] = useState<LiveFrame>({ fresh: false });
  const [det, setDet] = useState<DetectStatus | null>(null);
  const loadDet = () => api<DetectStatus>("/api/detect").then(setDet).catch(() => {});
  useEffect(() => {
    let dead = false;
    const f = () => api<LiveFrame>("/api/live").then((x) => { if (!dead) setFr(x); }).catch(() => {});
    f(); loadDet();
    const a = setInterval(f, 500), b = setInterval(loadDet, 2000);
    return () => { dead = true; clearInterval(a); clearInterval(b); };
  }, []);
  const ph = fr.fresh && fr.phase ? fr.phase : det?.running ? "starting" : "off";
  const v = PH[ph], q = fr.quality;
  const head = fr.fresh && fr.headline ? (ph === "alarm" && fr.alarm_text ? fr.alarm_text : fr.headline)
    : det?.running ? "正在啟動偵測…" : det?.external ? "偵測在別的視窗執行中" : "偵測還沒開始";
  const calPct = ph === "calibrating" && fr.cal_total ? 100 * (1 - (fr.cal_left || 0) / fr.cal_total) : null;
  const metrics: [string, string][] = [
    ["訊號每秒", fr.fresh && q ? `${q.pkt_rate.toFixed(0)} 筆` : fr.fresh ? `${(fr.pkt_per_s || 0).toFixed(0)} 筆` : "—"],
    ["遺失率", fr.fresh && q ? `${(q.loss * 100).toFixed(1)}%` : "—"],
    ["判斷過的候選", fr.fresh ? `${fr.n_cands ?? 0} 個` : "—"],
    ["跌倒警報", fr.fresh ? `${fr.n_alarms ?? 0} 次` : "—"],
  ];
  return (
    <>
      <article className={`lv-hero t-${v.tone}`} aria-live="polite">
        <div className="lv-orb"><span>{v.word}</span></div>
        <div className="lv-txt">
          <div className="lv-mode">{fr.fresh ? fr.mode_zh : det?.running ? det.opts?.label : "即時偵測"}{fr.fresh && fr.state && <em>活動狀態（參考）：{fr.state}</em>}</div>
          <h2>{head}</h2>
          <p>{fr.fresh && q && ph !== "unavailable" && ph !== "alarm" && ph !== "calibrating" ? `觀察品質：${q.text}` : v.say}</p>
          {calPct != null && <div className="lv-prog"><i style={{ width: `${calPct}%` }} /></div>}
        </div>
        <div className="lv-metrics">{metrics.map(([k, x]) => <div key={k}><small>{k}</small><b className="num">{x}</b></div>)}</div>
      </article>

      <div className="lv-grid">
        <article className="card lv-mon">
          <div className="card-hd"><h3><span className="ic"><Icon name="wave" /></span>WiFi 訊號（CSI）</h3><span className="lv-dim">最近 30 秒・和沒人時的差異</span></div>
          <div className="lv-heat-wrap">
            <Heat heat={fr.fresh ? fr.heat : null} />
            <div className="lv-yax"><span>114</span><span>子載波</span><span>0</span></div>
            {!fr.fresh && <div className="lv-empty">{det?.running ? "等偵測程式送來第一張畫面…" : "偵測開始後，這裡會即時顯示訊號"}</div>}
          </div>
          <div className="lv-legend"><span><i className="neg" />變弱</span><span><i className="zero" />和沒人時一樣</span><span><i className="pos" />變強</span><span className="lv-dim">人一動，訊號就亮起來</span></div>
          <div className="card-hd lv-sub"><h3><span className="ic"><Icon name="signal" /></span>動作指數</h3><span className="lv-dim">÷ 沒人時的基準・超過門檻才交給模型判斷</span></div>
          <MiChart fr={fr.fresh ? fr : { fresh: false, k: fr.k }} />
          <div className="lv-legend"><span><i className="ln" />動作指數</span><span><i className="th" />候選門檻</span><span><i className="dt" />判斷過、不是跌倒</span><span><i className="da" />跌倒警報</span></div>
        </article>

        <div className="lv-side">
          <article className="card">
            <div className="card-hd"><h3><span className="ic"><Icon name="gear" /></span>偵測控制</h3></div>
            {det ? <Controls det={det} reload={loadDet} /> : <p className="lv-dim">讀取中…</p>}
          </article>
          <article className="card">
            <div className="card-hd"><h3><span className="ic"><Icon name="doc" /></span>偵測紀錄</h3></div>
            {det?.log.length ? <pre className="lv-log">{det.log.join("\n")}</pre> : <p className="lv-dim">還沒有紀錄。</p>}
            <p className="note"><Icon name="shield" />偵測是獨立的程式：這個網頁當掉或關掉，跌倒警報和推播照樣運作。關掉儀表板時，它啟動的偵測會一起好好停掉。</p>
          </article>
        </div>
      </div>
    </>
  );
}
