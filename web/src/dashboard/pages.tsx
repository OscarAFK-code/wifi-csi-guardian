// 分頁：總覽／作息報告／一週紀錄／跌倒警報／設定（版面和 86dc26f 一樣）；「即時偵測」在 live.tsx
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Icon } from "../shared/Icon";
import { prefersReduced } from "../shared/motion";
import {
  SRC_NOTE, WD, api, fmt, hm, hourly, level, parse, plainSummary, post, todayIso,
  type AiCfg, type Alert, type Day, type Ev, type Report, type Source, type Stats, type Status, type WeekDay,
} from "./api";
import { Diffs, Kpi, Num, Pill, dayPill } from "./parts";

const Card = ({ icon, title, right, children, className = "", ...rest }: {
  icon?: Parameters<typeof Icon>[0]["name"]; title?: ReactNode; right?: ReactNode; children?: ReactNode; className?: string; id?: string;
}) => (
  <article className={`card ${className}`} {...rest}>
    {title && <div className="card-hd"><h3>{icon && <span className="ic"><Icon name={icon} /></span>}{title}</h3>{right}</div>}
    {children}
  </article>
);

/* =================== 總覽 =================== */
type Live = { sign: string; color: string; cls: string; title: string; say: string };
export function liveView(s: Status): Live {
  const alarm = !!(s.running && s.recent_alarm);
  if (!s.running) return {
    sign: "未連線", color: "", cls: "off", title: "即時系統現在沒有在執行",
    say: s.ts ? `最後一次收到資料是 ${Math.max(1, Math.round((s.age_s || 0) / 60))} 分鐘前。請確認接收板有接上，即時系統有在執行。`
      : "啟動即時系統之後，這裡每 2 秒會更新一次浴室現在的狀況。",
  };
  if (alarm) return { sign: "跌倒？", color: "var(--alert)", cls: "alarm", title: "5 分鐘內偵測到可能跌倒", say: "請馬上打電話給長輩，或直接過去確認。" };
  const M: Record<string, [string, string, string, string]> = {
    empty: ["無人", "var(--s-still)", "浴室現在沒有人", ""],
    active: ["有人", "var(--s-active)", "有人在浴室，正在走動", "走動、坐著這類狀態是模型推測的，只供參考。"],
    still: ["有人", "var(--s-active)", "有人在浴室，目前沒什麼動作", "可能是坐著或在洗澡；這類狀態是模型推測的，只供參考。"],
    lying: ["躺著", "var(--s-lying)", "浴室裡的人好像躺著不動", "如果不是預期中的情況，請打電話確認。"],
    unavailable: ["看不清", "var(--s-unavail)", "訊號不夠清楚，先暫停判斷", "這段時間不會發跌倒警報；持續 10 秒會通知家人。"],
  };
  const m = M[s.type || ""] || ["？", "var(--s-unavail)", "系統回報了不認得的狀態", ""];
  return { sign: m[0], color: m[1], cls: s.type === "unavailable" ? "off" : "", title: m[2], say: m[3] };
}

function Sign({ v }: { v: Live }) {
  const last = useRef(v.sign);
  const [flip, setFlip] = useState(false);
  useEffect(() => {
    if (last.current !== v.sign) { setFlip(true); const t = setTimeout(() => setFlip(false), 400); last.current = v.sign; return () => clearTimeout(t); }
  }, [v.sign]);
  return <div className={`sign ${v.cls}${flip ? " flip" : ""}`} style={{ ["--sc" as string]: v.color || undefined }}><div className="face"><span>{v.sign}</span></div></div>;
}

const REV = { pending: "還沒回報", confirmed: "真的跌倒", false_alarm: "誤報" } as const;

export function SysList({ status, ai }: { status: Status; ai: AiCfg | null; src?: Source }) {
  const on = ai && ai.provider && (ai.has_key || ai.provider === "ollama");
  return (
    <ul className="sys">
      <li><span>即時偵測</span>{status.running ? <Pill kind="ok">{status.source === "replay" ? "重播中" : "執行中"}</Pill> : <a className="btn small" href="#/live">開始偵測</a>}</li>
      <li><span>跌倒通知</span><b>Discord</b></li>
      <li><span>AI 作息摘要</span>{!ai ? <span>讀取中</span> : on
        ? <Pill kind="ok">{(ai.providers.find((p) => p.id === ai.provider) || { label: ai.provider }).label}・{ai.model}</Pill>
        : <a className="btn small" href="#/settings">設定 AI 摘要</a>}</li>
    </ul>
  );
}

export function Overview({ status, day, alerts, src, ai }: { status: Status; day: Day | null; alerts: Alert[]; src: Source; ai: AiCfg | null }) {
  const v = liveView(status), alarm = !!(status.running && status.recent_alarm), q = status.quality;
  const s = day?.stats, rules = new Set((s?.flags || []).map((f) => f.rule));
  return (
    <>
      <div className="g2">
        <article className={`card live${alarm ? " alarm" : ""}`} aria-live="polite">
          <div className="card-hd"><h3><span className="ic"><Icon name="door" /></span>浴室現在</h3>
            {status.running ? <Pill kind={alarm ? "alert" : "ok"}>{status.source === "replay" ? "重播中" : "連線中"}</Pill> : <Pill>未連線</Pill>}</div>
          <div className="live-body"><Sign v={v} /><div><h2>{v.title}</h2><p className="say">{v.say}</p></div></div>
          <div className="metrics">
            <div className="metric"><small>最後更新</small><b>{status.running ? `${Math.max(0, Math.round(status.age_s || 0))} 秒前` : "—"}</b></div>
            <div className="metric"><small>訊號每秒</small><b>{status.running && q?.state ? `${q.pkt_rate.toFixed(0)} 筆` : "—"}</b></div>
            <div className="metric"><small>遺失率</small><b>{status.running && q?.state ? `${(q.loss * 100).toFixed(1)}%` : "—"}</b></div>
          </div>
        </article>
        <Card icon="cal" title={!s ? "這一天" : s.date === todayIso() ? "今天" : `${parse(s.date).getMonth() + 1} 月 ${parse(s.date).getDate()} 日（週${WD[parse(s.date).getDay()]}）`} right={s && dayPill(s)}>
          <div className="today-stats">
            {!s ? null : !s.has_data ? <div style={{ gridColumn: "1/-1" }}><small>這一天沒有紀錄</small><b>—</b></div> : <>
              <div className={rules.has("visits_change") ? "w" : ""}><small>進出浴室</small><b className="num"><Num v={s.visits} /><span>次</span></b></div>
              <div className={rules.has("long_stay") ? "w" : ""}><small>最長一次</small><b className="num"><Num v={s.longest_minutes} /><span>分鐘</span></b></div>
              <div className={rules.has("night_more") ? "w" : ""}><small>夜間進出</small><b className="num"><Num v={s.night_visits} /><span>次</span></b></div>
            </>}
          </div>
          <p className="today-line">{s ? plainSummary(s).replace("整理在「和平常不同的地方」", "詳見下方") : ""}</p>
          <div className="today-ft"><span className="page-note">{day?.stats.sources?.includes("simulated") ? "模擬資料" : day?.stats.sources?.includes("replay") ? "重播：錄好的訊號重新播放" : SRC_NOTE[src]}</span><a className="btn small" href="#/report">看完整報告<Icon name="arrow" /></a></div>
        </Card>
      </div>
      <div className="g2e">
        <Card icon="alert" title="和平常不同的地方" right={<a href="#/report">作息報告</a>}>{s && <Diffs s={s} advice={false} />}</Card>
        <Card icon="bell" title="最近的跌倒警報" right={<a href="#/alerts">全部警報</a>}>
          {alerts.length ? <ul className="mini-alerts">{alerts.slice(0, 3).map((x) => (
            <li key={x.id}><span className="dot" /><div><b>{x.time}</b><br /><span>模型把握 {(x.p * 100).toFixed(0)}%・{x.notified ? "已通知家人" : "沒有通知"}</span></div><span className={`tag ${x.review}`}>{REV[x.review]}</span></li>
          ))}</ul> : <div className="calm"><Icon name="check" />這段期間沒有跌倒警報。</div>}
        </Card>
      </div>
      <Card icon="signal" title="系統狀態" right={<a href="#/settings">設定</a>}><SysList status={status} ai={ai} src={src} /></Card>
    </>
  );
}

/* =================== 作息報告 =================== */
const FILL: Record<string, string> = { active: "var(--s-active)", still: "var(--s-still)", lying: "var(--s-lying)", unavailable: "url(#hatch)" };
function Strip({ events }: { events: Ev[] }) {
  const ref = useRef<SVGSVGElement>(null);
  const [W, setW] = useState(1000);
  useLayoutEffect(() => {
    const el = ref.current!;
    const measure = () => setW(Math.max(Math.round(el.getBoundingClientRect().width) || 1000, 280));
    measure();
    const ro = new ResizeObserver(measure); ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const X = (s: number) => (s / 86400) * W, top = 22, h = 40;
  const ticks: number[] = []; for (let hh = 0; hh <= 24; hh += W < 600 ? 6 : 3) ticks.push(hh);
  return (
    <svg id="strip" ref={ref} viewBox={`0 0 ${W} 92`} role="img" aria-label="這一天每個時段的浴室狀態">
      <defs><pattern id="hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="5" height="5" fill="var(--tile-0)" /><rect width="2" height="5" fill="var(--s-unavail)" /></pattern></defs>
      {[[0, 6], [22, 24]].map(([a, b]) => <rect key={a} x={X(a * 3600)} y={8} width={X((b - a) * 3600)} height={5} rx={2.5} fill="var(--muted)" opacity={.35} />)}
      <text x={X(6 * 3600) + 6} y={14}>夜間</text>
      <text x={X(22 * 3600) - 6} y={14} textAnchor="end">夜間</text>
      <rect x={0} y={top} width={W} height={h} rx={6} fill="var(--tile-0)" />
      {events.filter((e) => FILL[e.type]).map((e, i) => (
        <rect key={i} x={X(e.start)} y={top} width={Math.max(X(e.end) - X(e.start), 2)} height={h} fill={FILL[e.type]}
          data-tip={`${e.zh}　${hm(e.start)}–${hm(e.end)}，${((e.end - e.start) / 60).toFixed(1)} 分鐘`} />
      ))}
      {events.filter((e) => e.type === "fall_alert").map((e, i) => {
        const x = X(e.start);
        return <g key={"a" + i}>
          <line x1={x} x2={x} y1={top - 4} y2={top + h + 4} stroke="var(--alert)" strokeWidth={2.5} />
          <circle cx={x} cy={top + h / 2} r={7} fill="var(--alert)" stroke="#fff" strokeWidth={2.5} data-tip={`可能跌倒的警報 ${hm(e.start)}`} />
          <text x={x + 10} y={top + h + 20} style={{ fill: "var(--alert)", fontWeight: 600 }}>警報 {hm(e.start)}</text>
        </g>;
      })}
      {ticks.map((hh) => <text key={hh} x={X(hh * 3600)} y={top + h + 20} textAnchor={hh === 0 ? "start" : hh === 24 ? "end" : "middle"}>{hh}:00</text>)}
    </svg>
  );
}

function Summary({ rep, s, loading }: { rep: Report | null; s: Stats; loading: boolean }) {
  if (loading || !rep) return <div><div className="skel"><i /><i /><i /><i /></div><p className="skel-note">AI 正在整理這一天的紀錄⋯</p></div>;
  if (rep.method === "llm") return (
    <div><p className="text">{rep.body}</p>
      <div className="foot"><span><Icon name="check" />由 {rep.by || "AI"}{rep.model ? `（${rep.model}）` : ""}整理，每個數字都已和紀錄核對</span></div></div>
  );
  const probs = rep.problems || [];
  const fail = probs.some((p) => p.startsWith("LLM 失敗"));
  const later = probs.some((p) => p.startsWith("LLM 稍後更新"));
  const why = !rep.llm_ready ? "還沒設定 AI，先顯示系統整理的重點。" : fail ? "AI 暫時連不上，先顯示系統整理的重點；稍後會自動再試。"
    : later ? "今天的數字剛更新，AI 摘要稍後會重寫，先顯示系統整理的重點。" : "AI 這次的版本沒有通過數字核對，先顯示系統整理的重點。";
  return (
    <div><p className="text">{plainSummary(s)}</p>
      <div className="foot"><span title={probs.join("；")}>{why}</span>
        {!(rep.llm_ready && !fail) && <a className="btn small" href="#/settings"><Icon name="spark" />{rep.llm_ready ? "檢查 AI 設定" : "設定 AI 摘要"}</a>}</div></div>
  );
}

export function ReportPage({ day, rep, repLoading }: { day: Day | null; rep: Report | null; repLoading: boolean }) {
  if (!day) return null;
  const s = day.stats, b = s.baseline, rules = new Set(s.flags.map((f) => f.rule));
  return (
    <>
      <div>{s.fall_alerts > 0 && <div className="banner"><Icon name="bell" />這一天有 {s.fall_alerts} 次疑似跌倒警報（{s.fall_alert_times.join("、")}），請確認長輩是否平安。</div>}</div>
      <div className="kpis">
        {!s.has_data ? <div className="empty" style={{ gridColumn: "1/-1" }}><Icon name="eye" />這一天沒有浴室使用紀錄。</div> : <>
          <Kpi label="進出浴室" val={s.visits} unit="次" base={b?.visits} flag={rules.has("visits_change")} />
          <Kpi label="合計待在浴室" val={s.total_minutes} unit="分鐘" sub="一整天加起來" />
          <Kpi label="平均每次" val={s.avg_minutes} unit="分鐘" base={b?.avg_minutes} />
          <Kpi label="最長的一次" val={s.longest_minutes} unit="分鐘" base={b?.longest_minutes} flag={rules.has("long_stay")} sub={s.longest_start ? `${s.longest_start} 開始` : ""} />
          <Kpi label="夜間進出" val={s.night_visits} unit="次" base={b?.night_visits} flag={rules.has("night_more")} sub={s.night_window} />
        </>}
      </div>
      <div className="g2">
        <Card className="summary" icon="spark" title="AI 作息摘要"
          right={rep && !repLoading ? (rep.method === "llm" ? <Pill kind="ok">AI 整理</Pill> : <Pill>系統整理</Pill>) : null}>
          <Summary rep={rep} s={s} loading={repLoading} />
        </Card>
        <Card icon="alert" title="和平常不同的地方" right={dayPill(s, true)}>
          <Diffs s={s} advice={true} />
          <p className="disclaim">本報告僅依浴室使用紀錄整理，不構成醫療判斷；如有疑慮請直接聯絡長者。</p>
        </Card>
      </div>
      <Card className="strip" icon="clock" title="這一天的 24 小時">
        <Strip events={day.events} />
        <div className="legend">
          <span><i style={{ background: "var(--s-active)" }} />有人在走動</span>
          <span><i style={{ background: "var(--s-still)" }} />有人、沒什麼動作</span>
          <span><i style={{ background: "var(--s-lying)" }} />躺著</span>
          <span><i style={{ background: "repeating-linear-gradient(135deg,var(--tile-0) 0 3px,var(--s-unavail) 3px 5px)" }} />看不清楚（暫停判斷）</span>
          <span><i style={{ background: "var(--tile-0)" }} />沒有人</span>
          <span><i style={{ background: "var(--alert)", borderRadius: "50%" }} />可能跌倒的警報</span>
        </div>
        <details className="more"><summary>看每一次進出的時間</summary>
          <div style={{ overflowX: "auto", marginTop: 12 }}><table id="visits"><tbody>
            <tr><th>進去</th><th>出來</th><th>分鐘</th><th>夜間</th></tr>
            {s.visit_list.length ? s.visit_list.map((v, i) => <tr key={i}><td>{v.start}</td><td>{v.end}</td><td>{v.minutes}</td><td>{v.night ? "是" : ""}</td></tr>)
              : <tr><td colSpan={4} style={{ color: "var(--muted)" }}>沒有進出紀錄</td></tr>}
          </tbody></table></div>
        </details>
      </Card>
    </>
  );
}

/* =================== 一週紀錄 =================== */
export type WeekData = { days: WeekDay[]; events: (Ev[] | null)[] };
export function WeekPage({ week, date, onPick }: { week: WeekData | null; date: string | null; onPick: (d: string) => void }) {
  const wall = useRef<HTMLDivElement>(null);
  const w = week?.days || [];
  const have = w.filter((x) => x.has_data);
  const avg = (k: "visits" | "longest" | "night") => have.reduce((a, x) => a + x[k], 0) / Math.max(1, have.length);
  const mean = { visits: avg("visits"), longest: avg("longest"), night: avg("night") };
  const hrs = week?.events.map((e) => (e ? hourly(e) : null)) || [];
  // 換了週次或資料才重播磁磚動畫（30 秒自動更新、數字沒變就不動）
  const key = w.map((x) => x.date).join("|") + "|" + hrs.map((h) => (h ? h.occ.map(level).join("") : "-")).join("|");
  const lastKey = useRef("");
  useEffect(() => {
    const el = wall.current;
    if (!el || !w.length || key === lastKey.current || prefersReduced()) { lastKey.current = key; return; }
    lastKey.current = key;
    el.classList.remove("reveal"); void el.offsetWidth; el.classList.add("reveal");
  }, [key, w.length]);
  if (!week) return null;
  const hi = (x: WeekDay, k: "visits" | "longest" | "night") => (have.length >= 3 && x[k] >= mean[k] * 1.5 && x[k] - mean[k] >= 1 ? " hi" : "");
  return (
    <>
      <div className="weekstats">
        <Kpi label="每天平均進出" val={+mean.visits.toFixed(1)} unit="次" sub={`${have.length} 天有紀錄`} />
        <Kpi label="最長一次（平均）" val={+mean.longest.toFixed(1)} unit="分鐘" sub="每天最長那一次的平均" />
        <Kpi label="和平常不同的天數" val={have.filter((x) => x.flags).length} unit="天" sub="日期旁有橘點" />
        <Kpi label="跌倒警報" val={have.reduce((a, x) => a + x.alerts, 0)} unit="次" sub="這 7 天合計" />
      </div>
      <Card icon="grid" title="每小時在浴室的時間" right={<Pill kind="quiet" dot={false}>點一列看那一天的報告</Pill>}>
        <div className="wall-scroll"><div className="wall" id="wall" ref={wall}>
          <span className="hd">日期</span>
          <div className="hours">{Array.from({ length: 24 }, (_, h) => <span key={h}>{h % 3 === 0 ? h : ""}</span>)}</div>
          <span className="hd num">進出</span><span className="hd num">最長</span><span className="hd num">夜間</span>
          <span className="hd">夜間</span>
          <div className="hours"><span className="nightbar" style={{ gridColumn: "1/span 6" }} /><span className="nightbar" style={{ gridColumn: "23/span 2" }} /></div>
          <span /><span /><span />
          {w.map((x, r) => {
            const sel = x.date === date ? " sel" : "", hr = hrs[r];
            const go = () => { if (x.has_data) onPick(x.date); };
            return [
              <button key={x.date + "d"} className={`date${sel}`} disabled={!x.has_data} title={`週${WD[parse(x.date).getDay()]}`} onClick={go}>
                {x.label}{x.flags > 0 && <span className="mk" title={`有 ${x.flags} 件事和平常不同`} />}</button>,
              <div key={x.date + "t"} className={`tiles${sel}${x.has_data ? "" : " nodata"}`} onClick={go}>
                {Array.from({ length: 24 }, (_, h) => {
                  const st = { ["--r" as string]: r, ["--c" as string]: h };
                  if (!hr) return <span key={h} className="tile" style={st} data-tip={`${x.label} 沒有紀錄`} />;
                  const m = hr.occ[h], lv = level(m), un = hr.unav[h] >= 30 && m === 0, al = hr.alerts.has(h);
                  const t = `${x.label} ${h}:00–${h + 1}:00　` + (m > 0 ? `在浴室 ${m < 1 ? "不到 1" : m.toFixed(0)} 分鐘` : un ? "看不清楚" : "沒有人") + (al ? "，有警報" : "");
                  return <span key={h} className={`tile${lv ? " l" + lv : ""}${un ? " unav" : ""}${al ? " alert" : ""}`} style={st} data-tip={t} />;
                })}
              </div>,
              ...(x.has_data
                ? [<span key={x.date + "v"} className={`n${hi(x, "visits")}`}>{x.visits}</span>, <span key={x.date + "l"} className={`n${hi(x, "longest")}`}>{fmt(x.longest)}</span>, <span key={x.date + "n"} className={`n${hi(x, "night")}`}>{x.night}</span>]
                : ["v", "l", "n"].map((k) => <span key={x.date + k} className="n" style={{ color: "var(--muted)" }}>–</span>)),
            ];
          })}
        </div></div>
        <p className="scroll-hint">← 左右滑動，看整天和右邊的次數 →</p>
        <div className="wall-legend">
          <span>在浴室的時間 0 分鐘<span className="ramp">{[0, 1, 2, 3, 4, 5].map((i) => <i key={i} className={`tile${i ? " l" + i : ""}`} />)}</span>超過 45 分鐘</span>
          <span><i className="tile alert" />可能跌倒的警報</span><span><i className="tile unav" />看不清楚</span>
          <span><b style={{ color: "var(--warn)" }}>橘色數字</b>比這週平均多一半以上</span>
        </div>
      </Card>
    </>
  );
}

/* =================== 跌倒警報 =================== */
export function AlertsPage({ alerts, onReview }: { alerts: Alert[]; onReview: (id: string, s: "confirmed" | "false_alarm") => void }) {
  const pend = alerts.filter((x) => x.review === "pending").length;
  return (
    <article className="card">
      {alerts.length ? <>
        <div className="card-hd"><h3><span className="ic"><Icon name="bell" /></span>警報紀錄</h3><Pill kind="quiet" dot={false}>共 {alerts.length} 筆・{pend} 筆還沒回報</Pill></div>
        <div style={{ overflowX: "auto" }}><table><tbody>
          <tr className="hdr"><th>時間</th><th>模型的把握</th><th>有沒有通知家人</th><th>家人回報</th><th /></tr>
          {alerts.map((x) => (
            <tr key={x.id}>
              <td className="when" data-label="時間"><span><span className="ic">●</span>{x.time}</span></td>
              <td data-label="模型的把握">{(x.p * 100).toFixed(0)}%</td>
              <td data-label="有沒有通知家人">{x.notified ? "有" : "沒有"}</td>
              <td data-label="家人回報"><span className={`tag ${x.review}`}>{REV[x.review]}</span></td>
              <td className="act" style={{ whiteSpace: "nowrap", textAlign: "right" }}>
                <button className="btn ghost small" onClick={() => onReview(x.id, "confirmed")}>是跌倒</button>{" "}
                <button className="btn ghost small" onClick={() => onReview(x.id, "false_alarm")}>是誤報</button>
              </td>
            </tr>
          ))}
        </tbody></table></div>
      </> : <div className="calm"><Icon name="check" />這段期間沒有跌倒警報。</div>}
    </article>
  );
}

/* =================== 設定 =================== */
const PROV_NOTE: Record<string, string> = { anthropic: "建議・目前使用", openai: "GPT 系列", gemini: "Google", ollama: "Llama、Gemma 等，不需金鑰" };
// 遮蔽顯示用的開頭（只顯示各家金鑰的固定格式，不送出真的金鑰開頭）
const KEY_HEAD: Record<string, string> = { anthropic: "sk-ant-api03-", openai: "sk-proj-", gemini: "AIza" };
const MODEL_HINT: Record<string, string> = { anthropic: "預設 claude-opus-5-5", openai: "填 OpenAI 的模型名稱", gemini: "填 Gemini 的模型名稱", ollama: "填本機已下載的模型，例如 llama3.1、gemma2" };

/* 手機觀看：網址和通行碼（後端只回給這台 Mac；手機上看不到這張卡） */
function PhoneAccess() {
  const [lan, setLan] = useState<{ enabled: boolean; url?: string; passcode?: string } | null>(null);
  useEffect(() => { api<{ enabled: boolean; url?: string; passcode?: string }>("/api/lan").then(setLan).catch(() => setLan(null)); }, []);
  if (!lan?.enabled) return null;
  return (
    <div className="set-row">
      <div><h3>手機觀看</h3><p className="desc">手機連同一個 Wi-Fi，打開網址、輸入通行碼。這張卡只有這台電腦看得到。</p></div>
      <div className="lan-box">
        <div><span className="lan-lb">網址</span><b className="lan-url">{lan.url}</b></div>
        <div><span className="lan-lb">通行碼</span><b className="lan-code">{lan.passcode}</b></div>
        <p className="note"><Icon name="lock" />每次重開儀表板都會換一組；輸入一次後手機會記住 24 小時。連不到時，Mac 改連手機熱點再重開儀表板。</p>
      </div>
    </div>
  );
}

export function SettingsPage({ ai, reloadAi, onSaved, big, setBig }: {
  ai: AiCfg | null; reloadAi: () => Promise<AiCfg>; onSaved: () => void; big: boolean; setBig: (b: boolean) => void;
}) {
  const [prov, setProv] = useState("anthropic");
  const [model, setModel] = useState(""), [auto, setAuto] = useState(true);
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<{ t: string; ok: boolean } | null>(null);
  const [busy, setBusy] = useState<"" | "save" | "test">("");
  const reset = (c: AiCfg) => { setProv(c.provider || "anthropic"); setModel(c.model || ""); setAuto(!c.model); setKey(""); };
  useEffect(() => { reloadAi().then(reset); setMsg(null); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!ai) return null;
  const meta = ai.providers.find((x) => x.id === prov);
  const shownModel = auto ? meta?.default_model || "" : model;
  const same = ai.provider === prov && ai.has_key;
  const on = ai.provider && (ai.has_key || ai.provider === "ollama");
  const body = () => ({ provider: prov, model: shownModel.trim(), api_key: key.trim() });
  const test = async () => {
    setBusy("test"); setMsg({ t: "測試中⋯", ok: true });
    try { const r = await post<{ ok: boolean; model?: string; error?: string }>("/api/settings/test", body()); setMsg(r.ok ? { t: `連線成功（${r.model}）`, ok: true } : { t: r.error || "失敗", ok: false }); }
    catch (e) { setMsg({ t: (e as Error).message, ok: false }); }
    setBusy("");
  };
  const save = async () => {
    setBusy("save");
    try { await post("/api/settings", body()); reset(await reloadAi()); setMsg({ t: "已儲存，摘要會改用新的設定重新產生。", ok: true }); onSaved(); }
    catch (e) { setMsg({ t: (e as Error).message, ok: false }); }
    setBusy("");
  };
  return (
    <article className="card">
      <div className="set-row">
        <div><h3>AI 作息摘要</h3><p className="desc">系統會自動把每天的紀錄寫成一段給家人看的白話摘要。選一個 AI 供應商，貼上你自己的 API 金鑰。</p></div>
        <div>
          <div className="ai-state">{on ? <Pill kind="ok">已啟用：{ai.providers.find((p) => p.id === ai.provider)?.label}・{ai.model}</Pill> : <Pill kind="warn">還沒設定：摘要先用系統整理的重點</Pill>}</div>
          <div className="provs">{ai.providers.map((p) => (
            <label className="prov" key={p.id}><input type="radio" name="prov" value={p.id} checked={prov === p.id} onChange={() => { setProv(p.id); setAuto(true); setModel(""); }} />
              <span><b>{p.label}</b><small>{PROV_NOTE[p.id] || ""}</small></span></label>
          ))}</div>
          <label className="field"><span>模型名稱</span><input value={shownModel} placeholder={meta?.default_model || "模型名稱"} autoComplete="off" spellCheck={false}
            onChange={(e) => { setAuto(false); setModel(e.target.value); }} /><small>{MODEL_HINT[prov] || ""}</small></label>
          {meta?.needs_key !== false && <label className="field"><span>API 金鑰</span>
            <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" spellCheck={false}
              placeholder={same ? `${KEY_HEAD[prov] || ""}${"•".repeat(24)}${ai.key_tail || "••••"}` : "貼上 API 金鑰"} />
            <small>{same ? "金鑰已遮蔽。要換金鑰就直接貼上新的；留白會沿用目前的金鑰。"
              : prov === "anthropic" ? "在 Claude Console（platform.claude.com）建立 API 金鑰後貼上。" : ""}</small></label>}
          <p className="note"><Icon name="lock" />金鑰只存在這台電腦（<code>config/llm.local.json</code>），不會傳回網頁、也不會進 git。</p>
          <p className="note"><Icon name="shield" />依競賽規定，不支援中國籍的模型與 API（例如 DeepSeek、Qwen、GLM）。</p>
          <div className="actrow">
            <button className="btn" type="button" disabled={!!busy} onClick={save}>儲存</button>
            <button className="btn ghost" type="button" disabled={!!busy} onClick={test}>測試連線</button>
            <span className={`msg${msg ? (msg.ok ? " ok" : " err") : ""}`} role="status">{msg?.t}</span>
          </div>
        </div>
      </div>
      <PhoneAccess />
      <div className="set-row">
        <div><h3>顯示</h3><p className="desc">放大全部的字，給長輩或遠一點的地方看。</p></div>
        <div><label className="switch"><span>字放大</span><input type="checkbox" checked={big} onChange={(e) => setBig(e.target.checked)} /></label></div>
      </div>
      <div className="set-row about">
        <div><h3>資料來源說明</h3></div>
        <div><p>所有紀錄放在同一條時間軸，不用切換。</p>
          <p>前一個月的歷史是展示用的模擬資料（由程式依一般作息產生，報告會標【模擬資料】）；即時系統的紀錄是真實量測；把浴室錄好的訊號重新播放時，報告和警報會標【重播展示】。</p></div>
      </div>
      <div className="set-row about">
        <div><h3>關於</h3></div>
        <div><p>浴室守護：無鏡頭的長輩浴室跌倒偵測。2026 全國 AI 專題創意競賽決賽展示版。</p>
          <p>本系統只依浴室的使用紀錄整理，不是醫療判斷；有疑慮請直接聯絡長輩。未使用中國籍的模型與 API。</p></div>
      </div>
    </article>
  );
}
