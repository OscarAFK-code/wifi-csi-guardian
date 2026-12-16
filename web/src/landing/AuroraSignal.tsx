// 首屏：48 條 WiFi 子載波，畫成極光（示意動畫，不是真實資料）
// 劇本（秒）：沒有人 → 有人走進來 → 倒下（尖峰）→ 不動，觀察 7.5 秒 → 發出警報 → 重來
import { useEffect, useRef } from "react";
import { prefersReduced } from "../shared/motion";

export type Stage = { at: number; e: number; t: string; s: string; fall?: boolean; alarm?: boolean };
export const SCRIPT: Stage[] = [
  { at: 0, e: .06, t: "浴室沒有人", s: "訊號很平靜（背景是 48 個子載波的示意）" },
  { at: 3.5, e: .55, t: "有人走進浴室", s: "人一動，WiFi 反射的路徑就跟著變" },
  { at: 9, e: 0, fall: true, t: "訊號突然大幅變化", s: "超過空浴室的 3.5 倍，開始觀察" },
  { at: 9.8, e: .035, t: "觀察 7.5 秒：有沒有在動", s: "跌倒的人躺著不動，坐下的人還會繼續動" },
  { at: 16.5, e: .035, alarm: true, t: "可能跌倒，發出警報", s: "倒下後約 8 秒，同時通知家人手機" },
  { at: 22.5, e: .06, t: "浴室沒有人", s: "示意動畫，重新播放" },
];
const LOOP = 24, FALL = 9, ALARM = 16.5, END = 22.5;
const N = 48, SPAN = 12, RATE = 30, M = SPAN * RATE;   // 48 條線、畫面寬 = 12 秒、每秒 30 個點

// 極光的兩個顏色：前排綠、後排紫藍
const GREEN = [124, 224, 195], VIOLET = [169, 184, 255];
const mix = (k: number) => GREEN.map((g, i) => Math.round(VIOLET[i] + (g - VIOLET[i]) * k)).join(",");

export function AuroraSignal({ onStage }: { onStage: (s: Stage) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const cb = useRef(onStage);
  cb.current = onStage;

  useEffect(() => {
    const cv = ref.current!, ctx = cv.getContext("2d")!;
    const reduce = prefersReduced();
    const buf = Array.from({ length: N }, () => new Float32Array(M));
    const ph = Array.from({ length: N }, (_, i) => [Math.random() * 6.28, Math.random() * 6.28, .6 + (i % 7) * .07]);
    let head = 0, simT = -SPAN, fallT: number | null = null, stage = -1, W = 0, H = 0, visible = true, raf = 0;
    const font = getComputedStyle(document.body).fontFamily;

    const resize = () => {
      const dpr = Math.min(devicePixelRatio || 1, 2);
      W = cv.clientWidth; H = cv.clientHeight;
      cv.width = W * dpr; cv.height = H * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const sample = (t: number) => {
      const lt = ((t % LOOP) + LOOP) % LOOP;
      let k = 0; SCRIPT.forEach((x, i) => { if (lt >= x.at) k = i; });
      const s = SCRIPT[k];
      if (k !== stage) {
        stage = k;
        if (s.fall) fallT = t;
        if (k === 0 || k === SCRIPT.length - 1) fallT = null;
        cb.current(s);
      }
      let e = s.e;
      if (lt >= FALL && lt < 9.8) e = 3.2 * Math.exp(-(lt - FALL) * 5.5) + .05;   // 倒下的尖峰
      if (lt >= 3.5 && lt < 4.5) e *= (lt - 3.5);                                // 走進來，慢慢變大
      for (let i = 0; i < N; i++) {
        const [a, b, f] = ph[i];
        const walk = Math.sin(t * 2.3 * f + a + i * .35) * Math.sin(t * .9 + b);
        buf[i][head] = e * (walk * .7 + (Math.random() - .5) * .9) + Math.sin(t * .5 + a) * .04;
      }
      head = (head + 1) % M;
    };
    const draw = () => {
      ctx.clearRect(0, 0, W, H);
      const top = H * .22, bottom = H * .9, gap = (bottom - top) / N;
      const x0 = W * .14, x1 = W * 1.02;
      const lt = ((simT % LOOP) + LOOP) % LOOP;
      if (fallT !== null) {                         // 倒下之後的觀察窗
        const age = simT - fallT;
        const fx = x1 - (age / SPAN) * (x1 - x0);
        const w = Math.min(age, 7.5) / SPAN * (x1 - x0);
        const alarm = lt >= ALARM && lt < END;
        ctx.fillStyle = alarm ? "rgba(214,64,88,.14)" : "rgba(124,224,195,.06)";
        ctx.fillRect(fx, top - 34, w, bottom - top + 44);
        ctx.strokeStyle = alarm ? "rgba(240,110,130,.95)" : "rgba(124,224,195,.5)";
        ctx.lineWidth = 1.2; ctx.setLineDash([4, 5]);
        ctx.beginPath(); ctx.moveTo(fx, top - 34); ctx.lineTo(fx, bottom + 10); ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = alarm ? "#ffc1cb" : "rgba(255,255,255,.72)";
        ctx.font = "500 13px " + font;
        ctx.fillText(alarm ? "可能跌倒" : "倒下", fx + 8, top - 14);
      }
      ctx.globalCompositeOperation = "lighter";      // 線疊在一起會變亮，像極光
      for (let i = 0; i < N; i++) {
        const depth = i / (N - 1);
        const y = top + i * gap, amp = gap * (2.4 + depth * 3.2), shift = (1 - depth) * W * .05;
        ctx.beginPath();
        for (let j = 0; j < M; j++) {
          const v = buf[i][(head + j) % M];
          const x = x0 + shift + (j / (M - 1)) * (x1 - x0 - shift);
          if (j) ctx.lineTo(x, y - v * amp); else ctx.moveTo(x, y - v * amp);
        }
        ctx.strokeStyle = `rgba(${mix(depth)},${.1 + depth * .42})`;
        ctx.lineWidth = .8 + depth * .8;
        ctx.stroke();
      }
      ctx.globalCompositeOperation = "source-over";
    };
    let last = performance.now(), acc = 0;
    const frame = (now: number) => {
      if (visible) {
        acc += Math.min(now - last, 100) / 1000;
        while (acc >= 1 / RATE) { simT += 1 / RATE; sample(simT); acc -= 1 / RATE; }
        draw();
      }
      last = now;
      raf = requestAnimationFrame(frame);
    };

    resize();
    const onResize = () => { resize(); draw(); };
    addEventListener("resize", onResize);
    for (let k = 0; k < M; k++) { simT += 1 / RATE; sample(Math.min(simT, -1e-6)); }   // 先用「沒有人」填滿 12 秒，開場從頭播
    simT = 0; draw();
    let io: IntersectionObserver | null = null;
    const onVis = () => { visible = !document.hidden; };
    if (reduce) {
      while (simT % LOOP < 13) { simT += 1 / RATE; sample(simT); }   // 減少動態效果：停在「觀察 7.5 秒」那一刻
      draw();
    } else {
      io = new IntersectionObserver(([en]) => { visible = en.isIntersecting && !document.hidden; });
      io.observe(cv);
      document.addEventListener("visibilitychange", onVis);
      raf = requestAnimationFrame(frame);
    }
    return () => {
      cancelAnimationFrame(raf); removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVis); io?.disconnect();
    };
  }, []);

  return <canvas ref={ref} className="aurora" aria-hidden="true" />;
}
