// 儀表板外框與資料流程（版面同 86dc26f：左側選單＋上方標題列；手機改成底部分頁列）
// 分頁用網址的 #/<頁名>，可以直接分享或重新整理
import { useCallback, useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "../shared/Icon";
import {
  SOURCES, SRC_LABEL, SRC_NOTE, SRC_SMALL, api, mdw, post, qs, todayIso,
  type AiCfg, type Alert, type Day, type Report, type Source, type Status, type WeekDay, type Ev,
} from "./api";
import { DatePicker, Tooltip } from "./parts";
import { LivePage } from "./live";
import { AlertsPage, Overview, ReportPage, SettingsPage, WeekPage, liveView, type WeekData } from "./pages";

type Page = "overview" | "live" | "report" | "week" | "alerts" | "settings";
const PAGES: Record<Page, [string, string, IconName, string]> = {
  overview: ["總覽", "浴室現在的狀況，和這一天的重點", "home", "總覽"],
  live: ["即時偵測", "WiFi 訊號、動作指數和模型判斷，每 0.5 秒更新；可以在這裡開始／停止偵測", "wave", "偵測"],
  report: ["作息報告", "", "doc", "報告"],
  week: ["一週紀錄", "每一格是一小時，顏色越深，那一小時待在浴室越久", "grid", "一週"],
  alerts: ["跌倒警報", "每次警報都可以回報是不是真的跌倒；回報只存在這台電腦，用來檢討誤報", "bell", "警報"],
  settings: ["設定", "AI 摘要、顯示和資料來源", "gear", "設定"],
};
const readPage = (): Page => { const p = (location.hash.match(/^#\/(\w+)/) || [])[1]; return (p && p in PAGES ? p : "overview") as Page; };
const readSrc = (): Source => { try { const s = localStorage.getItem("guardian-src"); if (SOURCES.includes(s as Source)) return s as Source; } catch { /* 無痕模式 */ } return "simulated"; };

export function App() {
  const [page, setPage] = useState<Page>(readPage);
  const [src, setSrc] = useState<Source>(readSrc);
  const [days, setDays] = useState<{ dates: string[]; flags: Record<string, number> }>({ dates: [], flags: {} });
  const [date, setDate] = useState<string | null>(null);
  const [day, setDay] = useState<Day | null>(null);
  const [week, setWeek] = useState<WeekData | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [status, setStatus] = useState<Status>({ running: false });
  const [ai, setAi] = useState<AiCfg | null>(null);
  const [rep, setRep] = useState<Report | null>(null);
  const [repLoading, setRepLoading] = useState(true);
  const [tick, setTick] = useState(0);              // 加一＝重新讀資料（30 秒自動更新、回報警報之後）
  const [big, setBigState] = useState(() => document.documentElement.classList.contains("big"));
  const [enter, setEnter] = useState(0);
  const repKey = useRef(""), repToken = useRef(0);

  // ---------- 分頁 ----------
  useEffect(() => {
    const on = () => { setPage(readPage()); setEnter((n) => n + 1); scrollTo(0, 0); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  useEffect(() => { document.title = `${PAGES[page][0]}｜浴室守護`; }, [page]);

  // ---------- 資料來源：換了就重新抓有紀錄的日子，日期跳到最新 ----------
  useEffect(() => {
    try { localStorage.setItem("guardian-src", src); } catch { /* 無痕模式 */ }
    let dead = false;
    api<{ dates: string[]; flags?: Record<string, number> }>("/api/days?source=" + src).then((d) => {
      if (dead) return;
      setDays({ dates: d.dates, flags: d.flags || {} });
      setDate(src === "simulated" ? d.dates[d.dates.length - 1] || null : todayIso());
      repKey.current = "";
    });
    return () => { dead = true; };
  }, [src]);

  // ---------- 這一天、這一週、警報 ----------
  useEffect(() => {
    if (!date && src === "simulated" && !days.dates.length) return;
    let dead = false;
    api<Day>("/api/day?" + qs(src, date)).then((d) => { if (!dead) { setDay(d); if (d.stats.date !== date) setDate(d.stats.date); } });
    return () => { dead = true; };
  }, [src, date, tick, days]);
  useEffect(() => {
    if (!date) return;
    let dead = false;
    (async () => {
      const w = (await api<{ days: WeekDay[] }>("/api/week?" + qs(src, date))).days;
      const ev = await Promise.all(w.map((x) => (x.has_data ? api<Day>("/api/day?" + qs(src, x.date)).then((d) => d.events) : Promise.resolve(null as Ev[] | null))));
      if (!dead) setWeek({ days: w, events: ev });
    })();
    return () => { dead = true; };
  }, [src, date, tick]);
  const loadAlerts = useCallback(() => api<{ alerts: Alert[] }>("/api/alerts?source=" + src).then((a) => setAlerts(a.alerts)), [src]);
  useEffect(() => { loadAlerts(); }, [loadAlerts, tick]);

  // ---------- AI 摘要：換了日期才顯示「整理中」；即時頁 30 秒更新時不要閃；舊的結果晚到就丟掉 ----------
  const loadReport = useCallback(async () => {
    if (!date) return;
    const my = ++repToken.current, key = src + date;
    if (key !== repKey.current) setRepLoading(true);
    repKey.current = key;
    let r: Report;
    try { r = await api<Report>("/api/report?" + qs(src, date)); } catch { r = { method: "template", problems: ["LLM 失敗：連線失敗"] }; }
    if (my !== repToken.current) return;
    setRep(r); setRepLoading(false);
  }, [src, date]);
  useEffect(() => { loadReport(); }, [loadReport, tick]);

  // ---------- 即時狀態每 2 秒；不是示範資料時，每 30 秒重新讀今天 ----------
  useEffect(() => {
    let dead = false;
    const go = () => api<Status>("/api/status").catch(() => ({ running: false } as Status)).then((s) => { if (!dead) setStatus(s); });
    go(); const t = setInterval(go, 2000);
    return () => { dead = true; clearInterval(t); };
  }, []);
  useEffect(() => {
    if (src === "simulated") return;
    const t = setInterval(() => setTick((n) => n + 1), 30000);
    return () => clearInterval(t);
  }, [src]);

  // 新的跌倒警報：資料來源切到偵測程式正在用的那個（即時／重播），並馬上重讀警報清單，不用等 30 秒
  const lastAlarm = useRef<number | null | undefined>(undefined);
  useEffect(() => {
    const t = status.last_alarm_ts ?? null;
    if (lastAlarm.current === undefined) { lastAlarm.current = t; return; }
    if (t && t !== lastAlarm.current) {
      if (status.source === "live" || status.source === "replay") setSrc(status.source);
      setTick((n) => n + 1);
    }
    lastAlarm.current = t;
  }, [status.last_alarm_ts, status.source]);

  const reloadAi = useCallback(() => api<AiCfg>("/api/settings").then((c) => { setAi(c); return c; }), []);
  useEffect(() => { reloadAi(); }, [reloadAi]);

  const setBig = (b: boolean) => {
    document.documentElement.classList.toggle("big", b); setBigState(b);
    try { localStorage.setItem("guardian-big", b ? "1" : "0"); } catch { /* 無痕模式 */ }
  };
  const review = async (id: string, s: "confirmed" | "false_alarm") => { await post("/api/review", { id, status: s }); setTick((n) => n + 1); };
  const pickDay = (d: string) => { setDate(d); location.hash = "#/report"; };

  // ---------- 標題列 ----------
  const s = day?.stats;
  const title = page === "report" && date ? `${mdw(date)}的作息報告` : PAGES[page][0];
  const sub = page === "report" ? (src === "simulated" ? "模擬資料" : SRC_NOTE[src]) + (s?.baseline ? `・和前 ${s.baseline.days} 天的平均比較` : "")
    : page === "week" && src === "simulated" ? PAGES.week[1] + "（模擬資料）" : PAGES[page][1];
  const alarm = !!(status.running && status.recent_alarm), lv = liveView(status);
  const pend = alerts.filter((x) => x.review === "pending").length;

  return (
    <>
      <aside className="side" aria-label="主選單">
        <a className="brand" href="/">
          <svg viewBox="0 0 30 30" width="30" height="30" aria-hidden="true">
            <rect x="1" y="1" width="13" height="13" rx="3.5" fill="#dfe9f5" /><rect x="16" y="1" width="13" height="13" rx="3.5" fill="#7ce0c3" />
            <rect x="1" y="16" width="13" height="13" rx="3.5" fill="#a9c3e2" /><rect x="16" y="16" width="13" height="13" rx="3.5" fill="#6c95c8" />
          </svg>
          浴室守護
        </a>
        <nav className="menu" aria-label="分頁">
          {(Object.keys(PAGES) as Page[]).map((p) => (
            <a key={p} href={`#/${p}`} aria-current={page === p ? "page" : undefined}><Icon name={PAGES[p][2]} />{PAGES[p][0]}
              {p === "alerts" && pend > 0 && <span className="badge">{pend}</span>}</a>
          ))}
        </nav>
        <div className="grow" />
        <div className="srcbox" role="group" aria-label="資料來源">
          <div className="lb">資料來源</div>
          <div className="opts">
            {SOURCES.map((x) => <button key={x} aria-pressed={src === x} onClick={() => setSrc(x)}><i /><span>{SRC_LABEL[x]}<small>{SRC_SMALL[x]}</small></span></button>)}
          </div>
        </div>
        <a className="home" href="/"><Icon name="back" />回到首頁</a>
      </aside>

      <div className="main">
        <header className="top">
          <div className="in">
            <div className="tl"><h1>{title}</h1><p className="sub">{sub}</p></div>
            <select className="msrc" aria-label="資料來源" value={src} onChange={(e) => setSrc(e.target.value as Source)}>
              {SOURCES.map((x) => <option key={x} value={x}>{SRC_LABEL[x]}</option>)}
            </select>
            {["overview", "report", "week"].includes(page) && <DatePicker src={src} date={date} dates={days.dates} flags={days.flags} onPick={setDate} />}
            <a className={`livechip${status.running ? " on" : ""}${alarm ? " alarm" : ""}`} href="#/overview"><i />
              <span>{!status.running ? "即時系統未連線" : alarm ? "可能跌倒！" : `浴室：${lv.sign}` + (status.source === "replay" ? "（重播）" : "")}</span></a>
          </div>
        </header>

        <main className="content">
          <section key={page + enter} className="page enter" data-page={page}>
            {page === "overview" && <Overview status={status} day={day} alerts={alerts} src={src} ai={ai} />}
            {page === "live" && <LivePage />}
            {page === "report" && <ReportPage day={day} rep={rep} repLoading={repLoading} />}
            {page === "week" && <WeekPage week={week} date={date} onPick={pickDay} />}
            {page === "alerts" && <AlertsPage alerts={alerts} onReview={review} />}
            {page === "settings" && <SettingsPage ai={ai} reloadAi={reloadAi} onSaved={() => { repKey.current = ""; loadReport(); }} big={big} setBig={setBig} />}
          </section>
        </main>
      </div>

      <nav className="tabbar" aria-label="分頁">
        {(Object.keys(PAGES) as Page[]).map((p) => (
          <a key={p} href={`#/${p}`} aria-current={page === p ? "page" : undefined}><Icon name={PAGES[p][2]} />{PAGES[p][3]}</a>
        ))}
      </nav>
      <Tooltip />
    </>
  );
}
