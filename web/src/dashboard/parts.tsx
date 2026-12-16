// 儀表板共用的小元件：KPI 卡、膠囊標籤、和平常不同的地方、日曆、提示框
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Icon, type IconName } from "../shared/Icon";
import { useCountUp } from "../shared/motion";
import { WD, fmt, iso, md, parse, todayIso, type Source, type Stats, type Flag } from "./api";

/* ---------- 數字：從舊值滾到新值（小數位數跟著目標值） ---------- */
export function Num({ v }: { v: number }) {
  const shown = useCountUp(v);
  const dec = Number.isInteger(v) ? 0 : 1;
  return <>{shown.toFixed(dec)}</>;
}

export function Pill({ kind = "", dot = true, children }: { kind?: string; dot?: boolean; children: ReactNode }) {
  return <span className={`pill ${kind}`}>{dot && <i />}{children}</span>;
}

/* ---------- KPI 卡：數字、和平常比較的長條、底下的說明 ---------- */
export function Kpi({ label, val, unit, base, flag, sub }: { label: string; val: number; unit: string; base?: number | null; flag?: boolean; sub?: string }) {
  let mid: ReactNode = null, foot: ReactNode = sub || "";
  if (base != null) {
    const max = Math.max(val, base) * 1.25 || 1;
    mid = <div className="bar"><i style={{ width: `${(val / max) * 100}%` }} /><b style={{ left: `calc(${(base / max) * 100}% - 1px)` }} title="平常" /></div>;
    foot = `平常約 ${fmt(base)} ${unit}` + (sub ? `・${sub}` : "");
  }
  return (
    <div className={`kpi${flag ? " warn" : ""}`}>
      <div className="lb">{label}{flag && <span className="chip">{val >= (base ?? 0) ? "比平常多" : "比平常少"}</span>}</div>
      <div className="val num"><Num v={val} /><small>{unit}</small></div>
      {mid}
      <div className="ft">{foot}</div>
    </div>
  );
}

/* ---------- 和平常不同的地方 ---------- */
const DIFF: Record<string, [IconName, string, (s: Stats) => [number, string, string, string]]> = {
  long_stay: ["clock", "停留時間比平常久", (s) => [s.longest_minutes, "分鐘", `平常最長約 ${fmt(s.baseline!.longest_minutes)} 分鐘`, `${s.longest_start} 開始的那一次`]],
  visits_change: ["door", "進出次數和平常不同", (s) => [s.visits, "次", `平常約 ${fmt(s.baseline!.visits)} 次`, ""]],
  night_more: ["moon", "夜間進出變多", (s) => [s.night_visits, "次", `平常約 ${fmt(s.baseline!.night_visits)} 次`, `夜間 ${s.night_window}`]],
};
function DiffItem({ f, s }: { f: Flag; s: Stats }) {
  const d = DIFF[f.rule];
  if (d && s.baseline) {
    const [v, u, usual, sub] = d[2](s);
    return (
      <li className={f.level}><span className="ic"><Icon name={d[0]} /></span><div><b>{d[1]}</b>{sub && <span>{sub}</span>}
        <div className="cmp"><strong className="num">{fmt(v)} {u}</strong><span>{usual}</span></div></div></li>
    );
  }
  const icon: IconName = f.rule === "fall_alert" ? "bell" : f.rule === "unavailable" ? "eye" : "alert";
  const title = f.rule === "fall_alert" ? "疑似跌倒警報" : f.rule === "unavailable" ? "部分時段無法判定" : "需要留意";
  return <li className={f.level}><span className="ic"><Icon name={icon} /></span><div><b>{title}</b><span>{f.text}</span></div></li>;
}
export function Diffs({ s, advice }: { s: Stats; advice: boolean }) {
  if (!s.has_data) return <div className="empty"><Icon name="eye" />這一天沒有紀錄，無法比較。</div>;
  if (!s.baseline && !s.flags.length) return <div className="empty"><Icon name="clock" />累積 3 天以上的紀錄，才會和平常比較。</div>;
  if (!s.flags.length) return <div className="calm"><Icon name="check" />這一天沒有需要特別注意的地方。</div>;
  return (
    <>
      <ul className="diffs">{s.flags.map((f, i) => <DiffItem key={f.rule + i} f={f} s={s} />)}</ul>
      {advice && <div className="advice"><Icon name="phone" /><div><b>建議撥個電話關心一下</b>直接問問長輩今天的狀況，不需要過度擔心。</div></div>}
    </>
  );
}
export function dayPill(s: Stats, short = false) {
  const fl = s.flags;
  if (!s.has_data) return <Pill dot={false}>沒有紀錄</Pill>;
  if (!s.baseline) return <Pill dot={false}>資料累積中</Pill>;
  if (fl.length) return <Pill kind={fl.some((f) => f.level === "high") ? "alert" : "warn"}>{fl.length} 件{short ? "" : "和平常不同"}</Pill>;
  return <Pill kind="ok">和平常差不多</Pill>;
}

/* ---------- 日曆：只能選有紀錄的日子 ---------- */
export function DatePicker({ src, date, dates, flags, onPick }: {
  src: Source; date: string | null; dates: string[]; flags: Record<string, number>; onPick: (d: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState(() => new Date());
  const box = useRef<HTMLDivElement>(null), btn = useRef<HTMLButtonElement>(null);
  const t = todayIso();
  const enabled = (d: string) => d <= t && (dates.includes(d) || (src !== "simulated" && d === t));
  const all = dates.length ? dates : [t];
  const lo0 = parse(all[0]), hi0 = parse(src === "simulated" ? all[all.length - 1] : t);
  const lo = new Date(lo0.getFullYear(), lo0.getMonth(), 1), hi = new Date(hi0.getFullYear(), hi0.getMonth(), 1);

  const show = () => { const d = date ? parse(date) : new Date(); setMonth(new Date(d.getFullYear(), d.getMonth(), 1)); setOpen(true); };
  useEffect(() => {
    if (!open) return;
    (box.current?.querySelector<HTMLButtonElement>(".sel") || box.current?.querySelector<HTMLButtonElement>("[data-d]:not([disabled])"))?.focus();
    const click = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); btn.current?.focus(); } };
    document.addEventListener("click", click); document.addEventListener("keydown", key);
    return () => { document.removeEventListener("click", click); document.removeEventListener("keydown", key); };
  }, [open]);
  useEffect(() => { setOpen(false); }, [date, src]);

  const y = month.getFullYear(), m = month.getMonth();
  const first = new Date(y, m, 1).getDay(), n = new Date(y, m + 1, 0).getDate();
  return (
    <div className="datepick">
      <button ref={btn} className="datebtn" aria-haspopup="dialog" aria-expanded={open} onClick={(e) => { e.stopPropagation(); if (open) setOpen(false); else show(); }}>
        <Icon name="cal" /><span>{date ? <>{md(date)}（週{WD[parse(date).getDay()]}）{date === t && <small> 今天</small>}</> : "選日期"}</span>
      </button>
      <div ref={box} className={`cal${open ? " open" : ""}`} role="dialog" aria-label="選日期">
        {open && <>
          <div className="cal-hd">
            <button type="button" aria-label="上個月" disabled={month <= lo} onClick={(e) => { e.stopPropagation(); setMonth(new Date(y, m - 1, 1)); }}><Icon name="left" /></button>
            <b>{y} 年 {m + 1} 月</b>
            <button type="button" aria-label="下個月" disabled={month >= hi} onClick={(e) => { e.stopPropagation(); setMonth(new Date(y, m + 1, 1)); }}><Icon name="right" /></button>
          </div>
          <div className="cal-grid">
            {WD.map((w) => <span className="wd" key={w}>{w}</span>)}
            {Array.from({ length: first }, (_, i) => <span key={"b" + i} />)}
            {Array.from({ length: n }, (_, i) => {
              const k = iso(new Date(y, m, i + 1));
              const cls = [dates.includes(k) ? "has" : "", flags[k] ? "flag" : "", k === date ? "sel" : "", k === t ? "today" : ""].join(" ");
              return <button key={k} type="button" className={cls} data-d={k} disabled={!enabled(k)} aria-current={k === date ? "date" : undefined}
                aria-label={md(k) + (flags[k] ? `，有 ${flags[k]} 件事和平常不同` : "")} onClick={() => { setOpen(false); onPick(k); }}>{i + 1}</button>;
            })}
          </div>
          <div className="cal-ft"><span><i />有紀錄</span><span><i className="w" />和平常不同</span></div>
        </>}
      </div>
    </div>
  );
}

/* ---------- 提示框：滑到有 data-tip 的東西上就顯示 ---------- */
export function Tooltip() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const move = (e: MouseEvent) => {
      const tip = ref.current!, t = (e.target as Element).closest?.("[data-tip]") as HTMLElement | null;
      if (!t) { tip.style.display = "none"; return; }
      tip.textContent = t.dataset.tip || ""; tip.style.display = "block";
      tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 16 + "px";
    };
    document.addEventListener("mousemove", move);
    return () => document.removeEventListener("mousemove", move);
  }, []);
  return <div id="tip" ref={ref} role="tooltip" />;
}
