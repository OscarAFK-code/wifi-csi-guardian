// 儀表板的資料：型別、API 呼叫、格式化。API 由 app/dashboard.py 提供（只聽 127.0.0.1）
export type Source = "all" | "simulated" | "live" | "replay";
export const SOURCES: Source[] = ["simulated", "live", "replay"];
export const SRC_LABEL: Record<Source, string> = { all: "全部紀錄", simulated: "一個月歷史", live: "今天（即時）", replay: "重播展示" };
export const SRC_SMALL: Record<Source, string> = { all: "", simulated: "模擬資料", live: "即時系統的紀錄", replay: "浴室資料重新播放" };
export const SRC_NOTE: Record<Source, string> = { all: "", simulated: "模擬資料", replay: "重播：錄好的訊號重新播放", live: "即時紀錄，資料還在累積" };

export type Flag = { rule: string; level: "high" | "medium" | "low" | string; text: string };
export type Baseline = { days: number; visits: number; avg_minutes: number; longest_minutes: number; night_visits: number };
export type Stats = {
  sources?: string[];
  date: string; has_data: boolean; visits: number; total_minutes: number; avg_minutes: number;
  longest_minutes: number; longest_start: string | null; night_visits: number; night_window: string;
  flags: Flag[]; baseline: Baseline | null; fall_alerts: number; fall_alert_times: string[];
  visit_list: { start: string; end: string; minutes: number; night: boolean }[];
};
export type Ev = { type: string; start: number; end: number; zh: string };
export type Day = { stats: Stats; events: Ev[] };
export type WeekDay = { date: string; label: string; has_data: boolean; visits: number; longest: number; night: number; flags: number; alerts: number };
export type Alert = { id: string; time: string; p: number; notified: boolean; review: "pending" | "confirmed" | "false_alarm" };
export type Report = { method: "llm" | "template"; body?: string; by?: string; model?: string; problems?: string[]; llm_ready?: boolean };
export type Status = {
  running: boolean; recent_alarm?: boolean; last_alarm_ts?: number | null; ts?: number; age_s?: number; type?: string; source?: string;
  quality?: { state?: string; pkt_rate: number; loss: number };
};
export type Provider = { id: string; label: string; default_model?: string; needs_key?: boolean };
export type AiCfg = { provider: string | null; model: string | null; has_key: boolean; key_tail?: string; providers: Provider[] };

export const api = <T,>(p: string): Promise<T> => fetch(p, { cache: "no-store" }).then((r) => r.json());
export const post = <T,>(p: string, body: unknown): Promise<T> =>
  fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .then(async (r) => { const j = await r.json(); if (!r.ok) throw new Error(j.error || String(r.status)); return j; });
export const qs = (src: Source, date?: string | null) => `source=${src}` + (date ? `&date=${date}` : "");

// ---------- 格式 ----------
export const WD = ["日", "一", "二", "三", "四", "五", "六"];
export const parse = (iso: string) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d); };
export const iso = (dt: Date) => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
export const md = (s: string) => { const d = parse(s); return `${d.getMonth() + 1} 月 ${d.getDate()} 日`; };
export const mdw = (s: string) => `${md(s)}（週${WD[parse(s).getDay()]}）`;
export const fmt = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1));
export const hm = (s: number) => `${String(Math.floor(s / 3600)).padStart(2, "0")}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`;
export const todayIso = () => new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Taipei" });

export function plainSummary(s: Stats) {
  if (!s.has_data) return "這一天沒有浴室使用紀錄，設備可能沒有開啟。";
  let t = `這一天進出浴室 ${s.visits} 次，合計約 ${fmt(s.total_minutes)} 分鐘`;
  if (s.longest_start) t += `，最長一次 ${fmt(s.longest_minutes)} 分鐘（${s.longest_start} 開始）`;
  t += "。";
  if (!s.baseline) return t + "累積 3 天以上的紀錄後，才會和平常比較。";
  return t + (s.flags.length ? `有 ${s.flags.length} 件事和平常不同，整理在「和平常不同的地方」。` : "整體和平常差不多。");
}

// ---------- 一週磁磚：每小時在浴室幾分鐘 ----------
const OCC = new Set(["active", "still", "lying"]);
export const level = (m: number) => (m <= 0 ? 0 : m <= 5 ? 1 : m <= 15 ? 2 : m <= 30 ? 3 : m <= 45 ? 4 : 5);
export function hourly(events: Ev[]) {
  const occ = new Array<number>(24).fill(0), unav = new Array<number>(24).fill(0), alerts = new Set<number>();
  for (const e of events) {
    if (e.type === "fall_alert") { alerts.add(Math.min(23, Math.floor(e.start / 3600))); continue; }
    const arr = OCC.has(e.type) ? occ : e.type === "unavailable" ? unav : null;
    if (!arr) continue;
    for (let h = Math.floor(e.start / 3600); h < 24 && h * 3600 < e.end; h++)
      arr[h] += (Math.min(e.end, (h + 1) * 3600) - Math.max(e.start, h * 3600)) / 60;
  }
  return { occ, unav, alerts };
}

// ---------- 即時偵測（ml/realtime.py 每 0.5 秒寫的畫面；app/detector.py 啟動／停止） ----------
export type Phase = "waiting" | "calibrating" | "ok" | "degraded" | "unavailable" | "alarm";
export type LiveFrame = {
  fresh: boolean; age_s?: number; ts?: number; mode?: string; mode_zh?: string; span?: number;
  phase?: Phase; headline?: string; cal_left?: number; cal_total?: number; alarm_text?: string | null;
  quality?: { pkt_rate: number; loss: number; noise_ratio: number | null; gap_s: number; state: string; text: string; reasons: string[] } | null;
  pkt_per_s?: number; n_cands?: number; n_alarms?: number; state?: string | null; cal_mi?: number | null; k?: number;
  heat?: number[][] | null; mi?: [number, number][]; cands?: [number, number, number, boolean][];
};
export type DetectMode = "table" | "bathroom" | "booth" | "replay";
export type DetectStatus = {
  running: boolean; external: boolean; started: number | null; exit: number | null; log: string[];
  opts: { mode: DetectMode | "adopted"; label: string; file?: string } | null;
  modes: Record<DetectMode, string>; has_model: boolean; has_table_model?: boolean; files: string[];
  file_notes?: Record<string, { from_sec: number; note: string }>;
};
