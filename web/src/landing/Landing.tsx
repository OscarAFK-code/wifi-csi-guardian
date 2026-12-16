// 首頁（產品介紹）。數字都和簡報、問答手冊一致：7/12、5.7 次/時、44 分鐘 0 誤報、約 8 秒、F1 0.67
import { useEffect, useRef, useState, type ReactNode } from "react";
import { AuroraSignal, SCRIPT, type Stage } from "./AuroraSignal";
import { Icon, Mark } from "../shared/Icon";
import { prefersReduced, useInView } from "../shared/motion";

/* ---------- 示意用的一週紀錄（固定的假資料，只是畫面示意） ---------- */
const pattern = (d: number, h: number) => {
  const base = [0, 0, 0, 0, 0, 0, 2, 3, 1, 0, 1, 0, 1, 0, 0, 1, 0, 0, 1, 2, 3, 2, 1, 0][h];
  const night = h === 2 && d % 3 === 0 ? 2 : 0;
  const odd = d === 6 && h === 15 ? 5 : d === 6 && h === 3 ? 2 : 0;
  return Math.min(5, Math.max(base, night, odd) + ((d * 7 + h * 3) % 11 === 0 ? 1 : 0));
};
const MOCK_DAYS = ["12/9", "12/10", "12/11", "12/12", "12/13", "12/14", "12/15"];

/* ---------- 導覽列：首屏上透明，往下捲變實心；往下收起、往上出現 ---------- */
function Nav() {
  const [solid, setSolid] = useState(false);
  const [hide, setHide] = useState(false);
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    let lastY = scrollY;
    const on = () => {
      const y = scrollY, heroH = document.querySelector<HTMLElement>(".hero")?.offsetHeight ?? 600;
      setSolid(y > heroH - 90);
      const focused = ref.current?.matches(":focus-within");
      if (y > 400 && y > lastY + 4 && !focused) setHide(true);
      else if (y < lastY - 4 || y < 400) setHide(false);
      lastY = y;
    };
    addEventListener("scroll", on, { passive: true }); on();
    return () => removeEventListener("scroll", on);
  }, []);
  return (
    <header ref={ref} className={`nav${solid ? " solid" : ""}${hide ? " hide" : ""}`}>
      <div className="wrap bar">
        <a className="brand" href="/" aria-label="浴室守護 首頁"><Mark />浴室守護</a>
        <nav className="links" aria-label="首頁導覽">
          <a href="#product">儀表板</a><a href="#how">運作方式</a><a href="#results">實測成果</a><a href="#privacy">隱私</a><a href="#faq">常見問題</a>
        </nav>
        <a className="btn" href="/app">進入儀表板</a>
      </div>
    </header>
  );
}

/* ---------- 首屏 ---------- */
function Hero() {
  const [stage, setStage] = useState<Stage>(SCRIPT[0]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const r = requestAnimationFrame(() => requestAnimationFrame(() => setReady(true)));
    const t = setTimeout(() => setReady(true), 400);   // 分頁在背景時 rAF 不跑：標題還是要出現
    return () => { cancelAnimationFrame(r); clearTimeout(t); };
  }, []);
  const lines = ["不裝鏡頭，", "也守得住", "浴室裡的家人。"];
  return (
    <section className={`hero${ready ? " ready" : ""}`} aria-labelledby="hero-title">
      <AuroraSignal onStage={setStage} />
      <div className="wrap">
        <div>
          <h1 id="hero-title">
            {lines.map((l, i) => <span className="ln" key={l}><span style={{ transitionDelay: `${120 + i * 110}ms` }}>{l}</span></span>)}
          </h1>
          <p className="lede">浴室守護讀取兩片 ESP32 之間 WiFi 訊號的細微變化，判斷有沒有人跌倒，發出警報並通知家人。不拍照、不錄音，長輩什麼都不用戴。</p>
          <div className="cta">
            <a className="btn solid" href="/app">進入儀表板</a>
            <a className="btn line" href="#how">看它怎麼判斷</a>
          </div>
        </div>
        <div className="foot">
          <ul className="facts">
            <li><Icon name="check" />沒有鏡頭和麥克風</li>
            <li><Icon name="check" />在家裡的電腦運算</li>
            <li><Icon name="check" />不必穿戴任何裝置</li>
          </ul>
          <div className={`readout${stage.alarm ? " alarm" : ""}`} aria-live="off">
            <i className="dot" /><b>{stage.t}</b><small>{stage.s}</small>
          </div>
        </div>
      </div>
    </section>
  );
}

/* ---------- 產品：儀表板大圖＋手機通知 ---------- */
function Product() {
  const [noticeRef, noticeIn] = useInView<HTMLDivElement>(.6);
  return (
    <section className="product" id="product" aria-labelledby="product-title">
      <div className="wrap">
        <div className="stage">
          <div className="screen" role="img" aria-label="家屬儀表板畫面示意：浴室現在沒有人、今天的進出次數、一週紀錄與 AI 作息摘要">
            <div className="chrome"><i /><i /><i /><span>127.0.0.1:8765/app</span></div>
            <div className="app">
              <aside><b><Mark size={16} />浴室守護</b><span className="on">總覽</span><span>作息報告</span><span>一週紀錄</span><span>跌倒警報</span><span>設定</span></aside>
              <div className="main">
                <h4>今天</h4>
                <div className="tile">
                  <div className="lock"><div className="win">無人</div><div><strong>浴室現在沒有人</strong><small>2 秒前更新，訊號每秒約 90 筆</small></div></div>
                  <div className="kpis">
                    <div><small>進出</small><b className="num">7<span>次</span></b></div>
                    <div className="hi"><small>最長一次</small><b className="num">40.6<span>分</span></b></div>
                    <div><small>夜間</small><b className="num">1<span>次</span></b></div>
                  </div>
                </div>
                <div className="tile"><small>這一週什麼時候用了浴室</small>
                  <div className="week">
                    {MOCK_DAYS.map((d, i) => <WeekRow key={d} label={d} row={i} />)}
                  </div>
                </div>
                <div className="tile summary"><b>AI 作息摘要</b>今天進出浴室 7 次，和平常差不多；下午有一次停留 40.6 分鐘，比平常最長的 20.3 分鐘久，建議撥個電話關心一下。</div>
              </div>
            </div>
          </div>
          <div ref={noticeRef} className={`notice${noticeIn ? " in" : ""}`} role="img" aria-label="手機通知示意">
            <span className="ic"><Icon name="bell" /></span>
            <div><b>可能跌倒：浴室</b><small>倒下後約 8 秒發出警報。請馬上打電話確認長輩是否平安。</small></div>
          </div>
        </div>

        <div className="intro">
          <h2 id="product-title">家人想知道的，<br />一頁就看得到。</h2>
          <p>現在浴室有沒有人、今天和平常有什麼不同、有沒有跌倒警報。數字都由程式從紀錄算出，AI 只負責寫成白話，寫完再逐一核對。</p>
        </div>
        <Bento />
      </div>
    </section>
  );
}
function WeekRow({ label, row }: { label: string; row: number }) {
  return <><span>{label}</span>{Array.from({ length: 24 }, (_, h) => <i key={h} className={`l${pattern(row, h)}`} />)}</>;
}

function Typing({ text, start }: { text: string; start: boolean }) {
  const [n, setN] = useState(() => (prefersReduced() ? text.length : 0));
  useEffect(() => {
    if (!start || n >= text.length) return;
    const t = setTimeout(() => setN(n + 1), 42);
    return () => clearTimeout(t);
  }, [start, n, text]);
  return <><span>{text.slice(0, n)}</span><span className="caret" /></>;
}

function Bento() {
  const [tlRef, tlIn] = useInView<HTMLDivElement>(.5);
  const [bubbleRef, bubbleIn] = useInView<HTMLDivElement>(.6);
  const [mwRef, mwIn] = useInView<HTMLDivElement>(.4);
  return (
    <div className="bento">
      <article className="cell a">
        <h3>倒下之後不動，才發警報</h3>
        <p>快速坐下和跌倒，倒下那一瞬間的訊號幾乎一樣。差別在之後：跌倒的人躺著不動。系統看到大幅變化後，再觀察 7.5 秒才判斷。</p>
        <div ref={tlRef} className={`timeline${tlIn ? " in" : ""}`} aria-hidden="true">
          <svg viewBox="0 0 700 100" preserveAspectRatio="none">
            <defs>
              <linearGradient id="tlg" x1="0" x2="1"><stop offset="0" stopColor="#a9b8ff" /><stop offset="1" stopColor="#7ce0c3" /></linearGradient>
            </defs>
            <rect className="tl-win" x="330" y="0" width="260" height="100" rx="8" />
            <path className="tl-wave" pathLength={1} d="M0 60 C20 56 30 64 50 60 S80 54 100 60 S130 66 150 58 S170 50 190 62 S215 74 235 54 S260 40 280 66 S300 80 310 50 L322 6 L334 96 L344 34 L352 70 C365 62 380 60 400 61 S440 60 470 60 S520 61 560 60 S620 60 700 60" />
            <line className="tl-mark" x1="590" y1="0" x2="590" y2="100" />
          </svg>
          <div className="tl-lbl"><span>有人走動</span><span>倒下，觀察 7.5 秒：有沒有在動</span><span>發出警報</span></div>
        </div>
      </article>
      <article className="cell b">
        <h3>每天一份白話摘要</h3>
        <p>進出次數、停留時間、夜間使用，和前 7 天比較。</p>
        <div ref={bubbleRef} className="bubble">
          <Typing start={bubbleIn} text="今天進出浴室 7 次，和平常差不多。夜間進出 1 次。下午有一次停留 40.6 分鐘，比平常久，建議撥個電話關心一下。" />
        </div>
      </article>
      <article className="cell c">
        <h3>一週紀錄，一眼看出不一樣</h3>
        <p>每一格是一小時，顏色越深，那一小時待在浴室越久。</p>
        <div ref={mwRef} className={`mini-week${mwIn ? " in" : ""}`} aria-hidden="true">
          {Array.from({ length: 24 * 5 }, (_, k) => <i key={k} className={`l${pattern(2 + Math.floor(k / 24), k % 24)}`} style={{ ["--k" as string]: k }} />)}
        </div>
      </article>
      <article className="cell d">
        <h3>看不清楚，就說看不清楚</h3>
        <p>訊號太少、中斷或被擋住時，系統先暫停判斷，不亂猜；持續 10 秒就通知家人。</p>
        <div className="states" aria-hidden="true">
          <div><i style={{ background: "var(--jarvi)" }} />有人在走動</div>
          <div><i style={{ background: "var(--manty)" }} />有人，沒什麼動作</div>
          <div><i className="hatch" />看不清楚，暫停判斷</div>
        </div>
      </article>
    </div>
  );
}

/* ---------- 運作方式：左邊步驟固定，右邊的圖捲到哪，左邊亮哪一步 ---------- */
const STEPS = [
  { h: "讀取 WiFi 訊號", p: "浴室兩端各放一片 ESP32-S3，一片發送、一片接收，每秒讀取約 90 筆通道狀態資訊（CSI），每筆有 114 個子載波。" },
  { h: "判斷是不是跌倒", p: "動作突然大於空浴室的 3.5 倍時，再看 7.5 秒「倒下後是不是不動」，由兩段式隨機森林判斷；把握度到 0.40 才發警報。" },
  { h: "通知家人", p: "發出警報，同時用 Discord 傳到家人手機。每天的紀錄整理成摘要，隨時在儀表板查看。" },
];
function How() {
  const [on, setOn] = useState(0);
  const panels = useRef<(HTMLDivElement | null)[]>([]);
  useEffect(() => {
    const io = new IntersectionObserver((ens) => ens.forEach((en) => {
      if (en.isIntersecting) setOn(Number((en.target as HTMLElement).dataset.i));
    }), { rootMargin: "-45% 0px -45% 0px" });
    panels.current.forEach((p) => p && io.observe(p));
    return () => io.disconnect();
  }, []);
  const panel = (i: number, label: string, tag: string, body: ReactNode) => (
    <div className={`panel${on === i || prefersReduced() ? " on" : ""}`} data-i={i} ref={(el) => { panels.current[i] = el; }} role="img" aria-label={label}>
      {body}<span className="tag">{tag}</span>
    </div>
  );
  return (
    <section className="how sec" id="how" aria-labelledby="how-title">
      <div className="wrap">
        <div className="intro">
          <h2 id="how-title">從 WiFi 訊號，<br />到家人的手機。</h2>
          <p>人一動，WiFi 在浴室裡反射的路徑就跟著變。我們把這些變化交給 AI 判斷，三個步驟都在家裡的電腦完成。</p>
        </div>
        <div className="scrolly">
          <ol className="steps">
            {STEPS.map((s, i) => (
              <li key={s.h} className={on === i ? "on" : ""}><span className="n num">{i + 1}</span><h3>{s.h}</h3><p>{s.p}</p></li>
            ))}
          </ol>
          <div className="panels">
            {panel(0, "示意：浴室兩端的兩片 ESP32", "兩片 ESP32-S3，放在浴室兩端、離地約 60 公分",
              <svg viewBox="0 0 520 360" aria-hidden="true">
                <rect x="20" y="20" width="480" height="320" rx="18" fill="none" stroke="rgba(124,224,195,.26)" strokeWidth="2" />
                <rect x="300" y="200" width="150" height="110" rx="55" fill="none" stroke="rgba(169,184,255,.24)" strokeWidth="2" />
                <rect x="60" y="56" width="120" height="70" rx="10" fill="none" stroke="rgba(169,184,255,.24)" strokeWidth="2" />
                {[0, 1, 2].map((k) => <circle key={k} className="pulse" cx="56" cy="270" r="150" fill="none" stroke="#7ce0c3" strokeWidth="1.5" />)}
                <rect x="40" y="256" width="32" height="28" rx="5" fill="#7ce0c3" />
                <rect x="448" y="76" width="32" height="28" rx="5" fill="#7ce0c3" />
                <text x="40" y="310" fill="rgba(255,255,255,.75)" fontSize="14">發送</text>
                <text x="448" y="130" fill="rgba(255,255,255,.75)" fontSize="14">接收</text>
                <text x="340" y="262" fill="rgba(255,255,255,.42)" fontSize="13">浴缸</text>
                <text x="96" y="96" fill="rgba(255,255,255,.42)" fontSize="13">洗手台</text>
              </svg>)}
            {panel(1, "示意：動作尖峰之後觀察 7.5 秒", "分得出跌倒和快速坐下：坐下的人之後還會繼續動",
              <svg viewBox="0 0 520 300" aria-hidden="true">
                <line x1="20" y1="110" x2="500" y2="110" stroke="rgba(240,110,130,.75)" strokeDasharray="6 6" />
                <text x="24" y="100" fill="rgba(255,255,255,.7)" fontSize="13">空浴室的 3.5 倍</text>
                <rect x="246" y="20" width="200" height="250" rx="12" fill="rgba(124,224,195,.09)" />
                <text x="256" y="44" fill="rgba(255,255,255,.8)" fontSize="13">之後 7.5 秒幾乎不動</text>
                <path d="M20 220 C40 214 60 226 80 218 S110 200 130 222 S160 236 180 210 S205 188 220 226 L232 40 L244 250 L254 196 C270 214 300 222 340 222 S420 221 500 222" fill="none" stroke="#7ce0c3" strokeWidth="2.4" />
                <circle cx="232" cy="40" r="6" fill="#e05a70" />
                <text x="186" y="30" fill="#ffc1cb" fontSize="13">尖峰</text>
              </svg>)}
            {panel(2, "示意：手機收到 Discord 通知", "家人手機收到的通知示意",
              <div className="phone" aria-hidden="true">
                <div className="clock num">10:12</div>
                <div className="msg first"><b><span>Discord</span><span>現在</span></b><strong>可能跌倒：浴室</strong>模型把握度 0.69。請馬上打電話確認長輩是否平安。</div>
                <div className="msg"><b><span>浴室守護</span><span>昨天</span></b>昨天的作息摘要已經整理好了。</div>
              </div>)}
          </div>
        </div>
      </div>
    </section>
  );
}

/* ---------- 成果 ---------- */
const HITS = [1, 1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 0];   // 只是排列方式；數量 = 7/12
function Results() {
  const [ref, inView] = useInView<HTMLDivElement>(.5);
  return (
    <section className="sec results" id="results" aria-labelledby="results-title">
      <div className="wrap">
        <div className="intro">
          <h2 id="results-title">在真實的浴室裡，<br />測過才說。</h2>
          <p>模型在 12/01 凍結之後才錄期末測試資料，數字沒有回頭調整。限制也一起寫在下面。</p>
        </div>
        <div className="result-grid">
          <div>
            <div ref={ref} className={`dots${inView ? " in" : ""}`} role="img" aria-label="期末測試 12 次跌倒，抓到 7 次">
              {HITS.map((h, i) => <i key={i} className={h ? "hit" : ""} style={{ ["--k" as string]: HITS.slice(0, i).filter(Boolean).length }} />)}
            </div>
            <div className="dots-cap"><b className="num">7 / 12</b><span>期末測試的 12 次跌倒，抓到 7 次</span></div>
          </div>
          <div className="figures">
            <div><b className="num">5.7<small>次／時</small></b><p>期末測試平常時段的誤報</p></div>
            <div><b className="num">0<small>次</small></b><p>照平常的樣子用浴室 44 分鐘，誤報 0 次</p></div>
            <div><b className="num">約 8<small>秒</small></b><p>倒下到發出警報（含觀察 7.5 秒）</p></div>
            <div><b className="num">0.67</b><p>F1，比規則法（0.25）和 1D-CNN（0.11）都好</p></div>
          </div>
        </div>
        <p className="caveat">跌倒都在軟墊上模擬，只在一間浴室收資料；坐馬桶時人會擋住訊號，系統會回報「看不清楚」。沒有警報不等於沒有跌倒，系統不取代緊急救援。</p>
      </div>
    </section>
  );
}

/* ---------- 隱私 ---------- */
function Stream() {
  const ref = useRef<HTMLDivElement>(null);
  const nums = () => Array.from({ length: 60 }, () => (90 + Math.random() * 20).toFixed(1)).join(" ");
  const [text, setText] = useState(nums);
  useEffect(() => {
    if (prefersReduced()) return;
    const t = setInterval(() => {
      const r = ref.current?.getBoundingClientRect();
      if (r && r.top < innerHeight && r.bottom > 0) setText(nums());
    }, 900);
    return () => clearInterval(t);
  }, []);
  return <div ref={ref} className="stream num" aria-hidden="true">{text}</div>;
}
function Privacy() {
  return (
    <section className="privacy sec" id="privacy" aria-labelledby="privacy-title">
      <div className="wrap">
        <div className="seen">
          <div className="view ours"><span className="label">浴室守護看到的</span><Stream /><div className="big">一串數字，<br />和「有人、沒人」。</div></div>
          <div className="view cam"><span className="label">攝影機會看到的</span><div className="big">浴室裡的畫面。<br />我們不拍。</div></div>
        </div>
        <div className="split">
          <div>
            <h2 id="privacy-title">看得到狀態，<br />看不到畫面。</h2>
            <ul className="checks">
              <li><Icon name="check" /><span>沒有鏡頭、沒有麥克風，不產生、不保存任何影像</span></li>
              <li><Icon name="check" /><span>偵測在家裡的電腦運算，紀錄只存在這台電腦</span></li>
              <li><Icon name="check" /><span>會連網的只有跌倒通知，和產生摘要時的統計數字（不含 WiFi 訊號）</span></li>
              <li><Icon name="check" /><span>沒有使用中國籍的模型與 API</span></li>
            </ul>
          </div>
          <table className="compare">
            <thead><tr><th scope="col"><span className="sr">項目</span></th><th scope="col">浴室守護</th><th scope="col">攝影機／穿戴裝置</th></tr></thead>
            <tbody>
              <tr><th scope="row">拍到畫面</th><td>不會</td><td>攝影機會</td></tr>
              <tr><th scope="row">洗澡的時候</th><td>照常偵測</td><td>手環常被拿下</td></tr>
              <tr><th scope="row">長輩要做的事</th><td>什麼都不用</td><td>記得穿戴、充電</td></tr>
              <tr><th scope="row">需要的硬體</th><td>兩片 ESP32</td><td>鏡頭或專用手環</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

/* ---------- 常見問題：展開、收合有高度動畫 ---------- */
const QA = [
  ["會拍到或錄到長輩嗎？", "不會。系統沒有鏡頭也沒有麥克風，只讀兩片 ESP32 之間 WiFi 訊號的細微變化（CSI）。人走動、坐著、倒下時，訊號變化的樣子不同，模型從這些變化判斷狀態。"],
  ["什麼時候會發跌倒警報？", "訊號突然大幅變化（至少是空浴室的 3.5 倍）之後，再看 7.5 秒「倒下後是不是不動」，模型把握度到 0.40 才發警報。"],
  ["「看不清楚」是什麼意思？", "訊號太少、中斷或太吵時，系統會承認看不清楚，先暫停判斷。持續 10 秒就通知家人「系統暫時無法監測」，請直接聯絡長輩。坐馬桶時人會擋住訊號，也會出現這個狀態。"],
  ["AI 摘要會不會亂講？", "數字都是程式從紀錄算出來的，AI 只負責寫成白話。寫完程式會逐一核對：數字要在紀錄裡、不能推論疾病或情緒、不能給醫療建議，不符合就改顯示系統整理的重點。"],
  ["需要什麼設備？", "兩片 ESP32-S3 開發板，和一台放在浴室外的電腦。板子放在浴室兩端、離地約 60 公分，接上電源就能用。"],
  ["能取代緊急救援嗎？", "不能。系統是多一層提醒，沒有警報不等於沒有跌倒；有疑慮請直接聯絡長輩，或撥打緊急電話。"],
];
function QAItem({ q, a }: { q: string; a: string }) {
  const d = useRef<HTMLDetailsElement>(null), ans = useRef<HTMLDivElement>(null);
  const onClick = (ev: React.MouseEvent) => {
    const el = d.current!, box = ans.current!;
    if (prefersReduced() || !box.animate) return;
    ev.preventDefault();
    if (el.open) {
      const h = box.offsetHeight;
      box.animate([{ height: h + "px", opacity: 1 }, { height: "0px", opacity: 0 }], { duration: 380, easing: "cubic-bezier(.2,.7,.1,1)" })
        .onfinish = () => { el.open = false; };
    } else {
      el.open = true;
      const h = box.offsetHeight;
      box.animate([{ height: "0px", opacity: 0 }, { height: h + "px", opacity: 1 }], { duration: 480, easing: "cubic-bezier(.2,.7,.1,1)" });
    }
  };
  return (
    <details ref={d}>
      <summary onClick={onClick}>{q}<span className="pm" aria-hidden="true"><Icon name="plus" /></span></summary>
      <div className="ans" ref={ans}><p>{a}</p></div>
    </details>
  );
}
function Faq() {
  return (
    <section className="sec" id="faq" aria-labelledby="faq-title">
      <div className="wrap faq">
        <h2 id="faq-title">家人最常問的事</h2>
        <div className="qa">{QA.map(([q, a]) => <QAItem key={q} q={q} a={a} />)}</div>
      </div>
    </section>
  );
}

export function Landing() {
  return (
    <>
      <a className="skip" href="#main">跳到主要內容</a>
      <Nav />
      <main id="main">
        <Hero />
        <Product />
        <How />
        <Results />
        <Privacy />
        <Faq />
        <section className="final" aria-labelledby="final-title">
          <div className="wrap">
            <h2 id="final-title">打開儀表板，<br />看看浴室現在的狀況。</h2>
            <p>即時狀態、每日作息摘要、跌倒警報紀錄，都在同一個地方。</p>
            <a className="btn solid" href="/app">進入儀表板</a>
          </div>
          <div className="wordmark" aria-hidden="true">浴室守護</div>
        </section>
      </main>
      <footer className="foot-bar">
        <div className="wrap">
          <span>浴室守護：無鏡頭的長輩浴室跌倒偵測。2026 全國 AI 專題創意競賽決賽展示</span>
          <span>本系統只依浴室的使用紀錄整理，不是醫療判斷；有疑慮請直接聯絡長輩。</span>
        </div>
      </footer>
    </>
  );
}
