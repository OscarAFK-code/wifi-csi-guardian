// 動畫用的小工具：全部尊重「減少動態效果」
import { useEffect, useRef, useState } from "react";

export const prefersReduced = () =>
  typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** 元素第一次進入畫面時變成 true（只觸發一次）；減少動態效果時一開始就是 true */
export function useInView<T extends Element>(threshold = 0.35) {
  const ref = useRef<T>(null);
  const [inView, setInView] = useState(() => prefersReduced());
  useEffect(() => {
    const el = ref.current;
    if (!el || inView) return;
    if (!("IntersectionObserver" in window)) { setInView(true); return; }
    const io = new IntersectionObserver(([en]) => { if (en.isIntersecting) { setInView(true); io.disconnect(); } }, { threshold });
    io.observe(el);
    return () => io.disconnect();
  }, [inView, threshold]);
  return [ref, inView] as const;
}

/** 數字從上一次的值滾到新的值（第一次從 0）；值沒變就不動 */
export function useCountUp(target: number, duration = 900) {
  const [shown, setShown] = useState(() => (prefersReduced() ? target : 0));
  const from = useRef(prefersReduced() ? target : 0);
  useEffect(() => {
    if (prefersReduced() || from.current === target) { from.current = target; setShown(target); return; }
    const start = from.current, t0 = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const k = Math.min(1, (now - t0) / duration), e = 1 - Math.pow(1 - k, 3);
      setShown(start + (target - start) * e);
      if (k < 1) raf = requestAnimationFrame(step);
      else from.current = target;
    };
    raf = requestAnimationFrame(step);
    // 分頁在背景時 rAF 不跑：時間到直接顯示最後的值
    const done = setTimeout(() => { from.current = target; setShown(target); }, duration + 300);
    return () => { cancelAnimationFrame(raf); clearTimeout(done); from.current = target; };
  }, [target, duration]);
  return shown;
}
