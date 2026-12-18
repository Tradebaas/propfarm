// Real Topstep account live on top (net, progress to the Combine target, buffer, status),
// then the top 3 funded shadow accounts of the propfarm. Data: lab.json + exec summary of the public dashboard.
const URL_LAB = "https://tradebaas.github.io/propfarm/lab.json";
const URL_EXEC = "https://raw.githubusercontent.com/Tradebaas/propfarm/exec/summary.json";
const FULL = { maxWidth: "infinity", maxHeight: "infinity" };
const system = ({ ground = { light: "#FFFFFF", dark: "#1F1F1F" }, well = { light: "#F4F4F4", dark: "#2C2C2C" }, ink = { light: "#1A1A1A", dark: "#EFEFEF" }, gray = { light: "#1A1A1AB3", dark: "#EFEFEFB3" }, accent = ink, muted = { light: "#1A1A1A9E", dark: "#EFEFEF8C" } } = {}) => {
  const t = (s, font, weight, o = {}) => Text(String(s), { font, weight, color: ink, lineLimit: 1, ...o });
  return { ground, well, ink, gray, accent, muted, t, second: (s, font = 15, o = {}) => t(s, font, "regular", { color: gray, ...o }),
    round: (icon, label, action, args, o = {}) => Button({ action, args }, Icon(icon, { label, font: 17, color: gray, width: 32, height: 32, ...o })),
    root: { containerBackground: { linear: [ground, ground] }, tint: accent, color: ink, lineGap: 3, padding: 4, ...FULL } }; };
const LEFT = { maxWidth: "infinity", frameAlign: "leading" };
// The grounds are the person's two wallpapers: #E3E2DE in light mode, #1C1B18 in dark mode (set by their Focus).
const P = (light, dark) => ({ light, dark });
const S = system({ ground: P("#E3E2DE", "#1C1B18"), well: P("#D8D7D2", "#2A2925"), ink: P("#343432", "#E3E2DE"), gray: P("#343432D1", "#E3E2DEBF"), accent: P("#BDBBB3", "#57544D"), muted: P("#343432C7", "#E3E2DEA8") });
const { t, second, root, accent } = S, DEEP = P("#2A2A28", "#EFEEEA"), UP = P("#37694A", "#8DBF9F"), DOWN = P("#9E4238", "#E08A7C"), TRACK = P("#34343229", "#E3E2DE2E");

const SHORT = { adx: "ADX", orb: "ORB", macd: "MACD", rsi: "RSI", nr: "NR", dow: "Day of week", tom: "Turn of month", pd_fade: "PD fade", ema_cross: "EMA cross", vwap_revert: "VWAP revert", vwap_trend: "VWAP trend", rvol_trend: "RVOL trend", prior_break: "Prior break" };
const nameOf = f => SHORT[f] || String(f || "?").replace(/_/g, " ").replace(/^./, c => c.toUpperCase());
const FIRM = { apex: "Apex", topstep: "Topstep" };
const nf = (locale, d) => new Intl.NumberFormat(locale, { maximumFractionDigits: d, minimumFractionDigits: d });
const money = (v, locale) => (v < 0 ? "−" : "+") + "$" + nf(locale, 0).format(Math.abs(Math.round(v)));
const kshort = (v, locale) => "$" + (Math.abs(v) >= 1000 ? nf(locale, 1).format(Math.abs(v) / 1000) + "K" : nf(locale, 0).format(Math.abs(Math.round(v))));
const mshort = (v, locale) => (v < 0 ? "−" : "+") + kshort(v, locale);
const dayName = (iso, locale) => { try { return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(iso + "T12:00:00Z")); } catch (e) { return iso; } };
// An amount: only its sign is green or red; the digits are private.
const amount = (s, font, weight, o = {}) => HStack({ spacing: 0 }, t(s[0], font, weight, { color: s[0] === "+" ? UP : DOWN, privacy: true }), t(s.slice(1), font, weight, { privacy: true, ...o }));
// The days in profit: the count is green from half of the days on, else red.
const daysLine = (a, font, { before, mid = "/", after = "winstdagen" } = {}) => HStack({ spacing: 3 }, before ? second(before + " ·", font) : null,
  t(a.plus + mid + a.days, font, "semibold", { color: a.plus * 2 >= a.days ? UP : DOWN, monospacedDigit: true }), second(after, font));
const payLine = (a, locale) => a.payouts > 0 ? (a.payouts === 1 ? "1 payout " : a.payouts + " payouts ") + kshort(a.paid, locale) : "";
const ECHT = () => t("ECHT", 12, "bold", { color: DEEP, padding: { horizontal: 8, vertical: 2 }, background: accent, clip: "capsule", label: "Echt account" });
const statusOf = r => r.stopped ? "gestopt" : r.pos ? "in positie" : "loopt";

// The motif: a podium step that holds the rank.
const step = (rank, s, font) => ZStack({ width: s, height: s }, RoundedRectangle({ fill: accent, radius: Math.round(s * 0.3), accentable: true }), t(rank, font, "bold", { color: DEEP }));
// The Combine bar: profit toward the +$6.000 target. A shape, so it carries no text.
const miniBar = (r, w) => { const span = Math.max(1, r.target - r.start), prog = Math.min(1, Math.max(0, (r.bal - r.start) / span)), up = r.bal >= r.start;
  return ZStack({ align: "leading", width: w, height: 10, label: "Voortgang naar het Combine-doel" },
    Capsule({ fill: TRACK, width: w, height: 10 }), Capsule({ fill: up ? UP : DOWN, width: Math.max(10, Math.round(w * (up ? prog : 0.05))), height: 10, accentable: true })); };

// The real account hero.
const realHero = (r, w, h, locale, big) => {
  if (!r) return VStack({ align: "leading", spacing: 8, height: h, maxWidth: "infinity", frameAlign: "topLeading" },
    HStack({ spacing: 8 }, ECHT(), second("wacht op sessie", 13)),
    t("Nog niet gekoppeld", big ? 22 : 17, "semibold", { color: S.gray, lineLimit: 2 }),
    big ? second("Zodra de uitvoerder draait, verschijnt hier het live account.", 13, { lineLimit: 3 }) : null);
  return VStack({ align: "leading", spacing: big ? 7 : 6, height: h, maxWidth: "infinity", frameAlign: "topLeading" },
    HStack({ spacing: 8, maxWidth: "infinity" }, ECHT(), second(big ? nameOf(r.family) + " " + r.market : nameOf(r.family), 13, { lineLimit: 1 }), Spacer({ minLength: 6 }), big ? second(statusOf(r), 13, { color: r.pos ? UP : S.gray }) : null),
    amount(money(r.net, locale), big ? 34 : 28, "bold", { accentable: true, contentTransition: "numericText" }),
    miniBar(r, w),
    big ? HStack({ spacing: 0, width: w }, second("nog " + kshort(Math.max(0, r.target - r.bal), locale) + " tot doel", 13, { privacy: true }),
      Spacer({ minLength: 6 }), second("buffer " + kshort(Math.max(0, r.bal - r.floor), locale), 13, { privacy: true }))
      : second("nog " + kshort(Math.max(0, r.target - r.bal), locale), 13, { privacy: true }));
};

// Per real trading day: the net result as a bar, with the win/loss count above.
const realChart = (r, h, locale) => VStack({ align: "leading", spacing: 8, height: h, maxWidth: "infinity" },
  HStack({ spacing: 4, height: 16 }, t(r ? r.win : 0, 13, "semibold", { color: UP, monospacedDigit: true }), second("winstdagen ·", 13),
    t(r ? r.los : 0, 13, "semibold", { color: DOWN, monospacedDigit: true }), second("verliesdagen", 13)),
  r && r.days.length ? Chart({ type: "bar", data: r.days.map(x => ({ x: dayName(x.day, locale), y: Math.round(x.net), color: x.net >= 0 ? UP : DOWN })), barRadius: 4, axisColor: S.gray, yAxis: false, height: h - 24, maxWidth: "infinity" })
    : second("Nog geen gesloten dag", 13, { height: h - 24 }));

// A one-line funded row (large): step, name and market, then amount.
const row1 = (a, i, h, locale) => HStack({ spacing: 8, height: h, maxWidth: "infinity", align: "center" }, step(String(i + 1), 24, 13),
  t(nameOf(a.family) + " " + a.market, 13, "semibold", { ...LEFT, lineLimit: 1 }),
  amount(mshort(a.profit, locale), 14, "semibold", { monospacedDigit: true }));
// A rich two-line funded row (extraLarge, iPad): step, name and days, then profit and payout.
const row2 = (a, i, h, locale) => HStack({ spacing: 8, height: h, maxWidth: "infinity" }, step(String(i + 1), 26, 13),
  VStack({ align: "leading", spacing: 3, ...LEFT }, t(nameOf(a.family) + " " + a.market, 13, "semibold", { lineLimit: 1 }), daysLine(a, 13, { before: FIRM[a.firm] })),
  VStack({ align: "trailing", spacing: 3, width: 76 }, amount(mshort(a.profit, locale), 13, "semibold", { monospacedDigit: true }), second(payLine(a, locale) ? kshort(a.paid, locale) + " uit" : "", 13, { hidden: !(a.payouts > 0), privacy: true })));
// A full funded card for the small family: one account per page, paged through.
const bigCell = (a, i, h, locale) => VStack({ align: "leading", spacing: 6, height: h, maxWidth: "infinity", frameAlign: "topLeading" },
  HStack({ spacing: 8, maxWidth: "infinity" }, step(String(i + 1), 20, 13), t(nameOf(a.family), 13, "semibold", { lineLimit: 1, minScale: 0.7 })),
  amount(mshort(a.profit, locale), 24, "bold", { accentable: true, monospacedDigit: true }),
  daysLine(a, 13, { after: "dgn winst" }));

const fundedTitle = ctx => "Top " + Math.min(3, (ctx.state.top || []).length || 3) + " funded" + (ctx.state.n ? " van " + ctx.state.n : "");
const fundedList = (ctx, rowFn, rowH, titleFont, headerH, trailPad) => { const top = ctx.state.top || [];
  return List({ id: "funded", spacing: 0 },
    Header({ height: headerH || 28, align: "center" }, t(fundedTitle(ctx), titleFont, "semibold", { ...LEFT, lineLimit: 1, minScale: 0.8, padding: { trailing: trailPad || 0 } })),
    ...(top.length ? top.map((a, i) => rowFn(a, i, rowH, ctx.locale)) : [second("Nog geen funded", 13, { maxWidth: "infinity", maxHeight: "infinity", frameAlign: "topLeading" })])); };
const stale = ctx => ctx.state.loaded && ctx.now - ctx.state.loaded > 2 * 60 * 60000;

widget = {
  layout: 2,
  initialState: { at: "", loaded: 0, top: [], n: 0, plus: 0, trail: [], real: null },
  refreshMinutes: 15,
  async load(ctx) {
    const bust = "?t=" + Math.floor(ctx.now / 60000);  // minute-level cache-buster: always the fresh stand
    // The real account (exec) loads on its own, so a hiccup in the lab data can never hide it.
    try {
      const rx = await fetch(URL_EXEC + bust);
      if (rx.ok) {
        const x = await rx.json(), s = x && Array.isArray(x.strategies) ? x.strategies[0] : null;
        if (s && s.combine_real) {
          const by = {};
          (s.trades || []).forEach(tr => { if (tr && tr.real) { const k = tr.day; by[k] = (by[k] || 0) + (+tr.real.net || 0); } });
          const days = Object.keys(by).sort().map(k => ({ day: k, net: by[k] }));
          const c = s.combine_real, target = +c.target || 0, bal = +c.balance || 0, net = +s.real_net || 0;
          ctx.state.real = { family: s.family, market: s.market, net, bal, floor: +c.floor || 0, target,
            start: target ? target - 6000 : bal - net, status: c.status || "active", pos: !!s.position, stopped: !!x.stopped,
            days: days.slice(-8), win: days.filter(e => e.net > 0).length, los: days.filter(e => e.net < 0).length };
        } else ctx.state.real = null;
      }
    } catch (e) { /* keep last real state */ }
    try {
      const rl = await fetch(URL_LAB + bust);
      if (rl.ok) {
        const d = await rl.json();
        if (d && Array.isArray(d.funded_top)) {
          ctx.state.top = d.funded_top.slice(0, 3).map(a => ({ family: a.family, market: a.market, firm: a.firm, funded: a.funded_on || "", days: +a.days || 0, plus: +a.plus_days || 0, profit: +a.profit || 0, payouts: +a.payouts || 0, paid: +a.paid || 0 }));
          const trail = Array.isArray(d.funded_trail) ? d.funded_trail : [], last = trail[trail.length - 1] || {};
          ctx.state.n = +last.n || 0; ctx.state.plus = +last.plus || 0;
          ctx.state.trail = trail.slice(-8).map(x => ({ day: x.day, n: +x.n || 0, plus: +x.plus || 0 }));
          ctx.state.at = String(d.generated || "").slice(0, 10);
        }
      }
    } catch (e) { /* keep last funded list */ }
    ctx.state.loaded = ctx.now;
  },
  leftOut: { small: ["refresh"] },
  actions: { async refresh(ctx) { await widget.load(ctx); } },
  render(ctx) {
    const W = ctx.width, H = ctx.height, f = ctx.family, L = ctx.locale, cw = W - 40, ch = H - 40, L0 = { ...root, align: "leading", spacing: 0 }, r = ctx.state.real;
    const pad = { horizontal: 4, bottom: 4 };
    const again = side => S.round("arrow-clockwise", "Vernieuwen", "refresh", undefined, { frameAlign: side });
    const old = stale(ctx) ? Text({ date: ctx.state.loaded, style: "relative", font: 13, color: S.muted, lineLimit: 1 }) : null;

    if (f === "small") {
      const top = ctx.state.top || [];
      return VStack({ ...L0, padding: pad }, List({ id: "funded", spacing: 0 },
        Header({ height: 32 }, t("Top 3", 15, "semibold", { ...LEFT, lineLimit: 1, minScale: 0.8 })),
        ...(top.length ? top.map((a, i) => bigCell(a, i, ch - 28, L)) : [second("Nog geen funded", 13, { maxWidth: "infinity", maxHeight: "infinity", frameAlign: "topLeading" })])));
    }

    if (f === "medium") {
      const barH = 34;
      const bar = r ? HStack({ spacing: 8, height: barH, maxWidth: "infinity", align: "center" },
          ECHT(), amount(money(r.net, L), 22, "bold", { accentable: true }), second("nog " + kshort(Math.max(0, r.target - r.bal), L), 13, { privacy: true }),
          Spacer({ minLength: 6 }), again("trailing"))
        : HStack({ spacing: 8, height: barH, maxWidth: "infinity", align: "center" }, ECHT(), t("Nog niet gekoppeld", 15, "semibold", { color: S.gray }), Spacer({ minLength: 6 }), again("trailing"));
      return VStack({ ...L0, spacing: 8, padding: pad }, bar, fundedList(ctx, row1, 26, 13, 26, 0));
    }

    const head = HStack({ spacing: 8, height: 32, maxWidth: "infinity" },
      VStack({ align: "leading", spacing: 0, ...LEFT }, t("Propfarm", 17, "semibold", { minScale: 0.8 }), old), again("trailing"));

    if (f === "extraWide") {
      const halfW = Math.floor((W - 40 - 32) / 2), body = ch + 4 - 32 - 12;
      return VStack({ ...L0, spacing: 12, padding: pad }, head,
        HStack({ spacing: 32, align: "top", height: body, maxWidth: "infinity" },
          VStack({ align: "leading", spacing: 16, width: halfW, height: body }, realHero(r, halfW, 122, L, true), realChart(r, body - 122 - 16, L)),
          VStack({ align: "leading", spacing: 0, width: halfW, height: body }, fundedList(ctx, row2, 56, 15, 28, 0))));
    }

    if (f === "extraLarge") {
      return VStack({ ...L0, spacing: 0, padding: pad }, head, Spacer({ minLength: 12 }),
        realHero(r, cw, 140, L, true), Spacer({ minLength: 14 }), realChart(r, 120, L), Spacer({ minLength: 14 }),
        fundedList(ctx, row2, 56, 15, 28, 0));
    }

    // large
    return VStack({ ...L0, spacing: 0, padding: pad }, head, Spacer({ minLength: 10 }),
      realHero(r, cw, 94, L, false), Spacer({ minLength: 12 }), fundedList(ctx, row1, 46, 15, 28, 0));
  },
  extraWide: ctx => widget.render(ctx),
  lockScreen: {
    circular: ctx => { const r = ctx.state.real, a = (ctx.state.top || [])[0], v = r ? r.net : a ? a.profit : null;
      return VStack({ spacing: 0 }, Text(r ? "Echt" : "Top", { font: 13, color: "secondary" }), Text(v == null ? "–" : kshort(v, ctx.locale), { font: 15, weight: "bold", lineLimit: 1, minScale: 0.6, privacy: true })); },
    rectangular: ctx => { const r = ctx.state.real, a = (ctx.state.top || [])[0];
      return VStack({ align: "leading", spacing: 0, maxWidth: "infinity", frameAlign: "leading" },
        Text(r ? "Echt account" : "Top funded", { font: 15, weight: "semibold", lineLimit: 1 }),
        Text(r ? nameOf(r.family) + " " + r.market : a ? nameOf(a.family) + " " + a.market : "Nog niet gekoppeld", { font: 15, lineLimit: 1 }),
        r ? Text(money(r.net, ctx.locale) + " · nog " + kshort(Math.max(0, r.target - r.bal), ctx.locale), { font: 15, lineLimit: 1, minScale: 0.6, privacy: true })
          : a ? Text(money(a.profit, ctx.locale) + " · " + a.plus + "/" + a.days + " dgn", { font: 15, lineLimit: 1, minScale: 0.6, privacy: true }) : null); },
    inline: ctx => { const r = ctx.state.real, a = (ctx.state.top || [])[0];
      return Text(r ? "Echt " + money(r.net, ctx.locale) : a ? "Top funded " + money(a.profit, ctx.locale) : "Propfarm", { lineLimit: 1, privacy: !!(r || a) }); },
  },
};
