// Stacked strip charts that share one crosshair. Drag to zoom. Optionally drives a machine drawing.
const papers = new WeakMap()

function createPaper(root) {
  const p = { cursor: null, range: null, rows: [], sig: null }
  const els = {}
  for (const c of ["wrap", "stage", "moment", "risk", "note", "help", "reset", "paper", "strips", "over", "hair", "brush", "axis"])
    els[c] = $(root, "." + c)
  const stamp = $(els.hair, "span")

  // Time the logger was off is folded to a narrow gap: p.u holds each reading's place on that shorter scale.
  const convert = (from, to) => (v) => {
    let lo = 0, hi = from.length - 1
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; from[mid] <= v ? (lo = mid) : (hi = mid) }
    return to[lo] + ((v - from[lo]) / (from[hi] - from[lo] || 1)) * (to[hi] - to[lo])
  }
  const place = (ms) => convert(p.d.times, p.u)(ms)
  const bounds = () => (p.range ? p.range.map(place) : [0, p.u.at(-1)])
  const xOf = (ms) => { const [a, b] = bounds(); return (place(ms) - a) / (b - a || 1) }
  function fold() {
    const t = p.d.times, steps = t.slice(1).map((v, i) => v - t[i])
    p.gap = Math.max(1000, ([...steps].sort((a, b) => a - b)[steps.length >> 1] || 1000) * 6)
    const running = steps.reduce((sum, s) => sum + (s > p.gap ? 0 : s), 0)
    const width = Math.max(p.gap, running / 50)
    p.u = [0]
    steps.forEach((s) => p.u.push(p.u.at(-1) + (s > p.gap ? Math.min(s, width) : s)))
  }
  const inView = () => {
    const [a, b] = bounds(), t = p.u
    let lo = 0, hi = t.length - 1
    while (lo < hi && t[lo] < a) lo++
    while (hi > lo && t[hi] > b) hi--
    return [lo, hi]
  }
  const nearest = (ms) => {
    const t = p.d.times
    let lo = 0, hi = t.length - 1
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; t[mid] < ms ? (lo = mid) : (hi = mid) }
    return ms - t[lo] < t[hi] - ms ? lo : hi
  }

  function drawRow(row) {
    const { r, canvas } = row, [ctx, w, h] = fit(canvas), t = p.d.times, [lo, hi] = inView()
    const ink = p.c.ink, pad = 8
    let min = r.min ?? Infinity, max = r.max ?? -Infinity
    if (r.min == null || r.max == null) {
      for (let i = lo; i <= hi; i++) if (r.values[i] != null) { min = Math.min(min, r.values[i]); max = Math.max(max, r.values[i]) }
      if (r.usual != null) { min = Math.min(min, r.usual); max = Math.max(max, r.usual) }
      if (r.floor0) min = Math.min(min, 0)
      const room = Math.max((max - min) * 0.08, Math.abs(max) * 0.02, 1e-6)
      if (!(r.floor0 && min === 0)) min -= room
      max += room
    }
    if (!isFinite(min)) return
    const [ua, ub] = bounds(), x = (i) => ((p.u[i] - ua) / (ub - ua || 1)) * w, y = (v) => h - pad - ((v - min) / (max - min || 1)) * (h - pad * 2)
    row.y = y

    if (r.usual != null) {
      ctx.strokeStyle = css(p.c.go, 0.75)
      ctx.setLineDash([2, 4])
      ctx.beginPath(); ctx.moveTo(0, y(r.usual)); ctx.lineTo(w, y(r.usual)); ctx.stroke()
      ctx.setLineDash([])
    }
    for (const l of r.limits ?? []) {
      ctx.strokeStyle = css(p.c[l.color])
      ctx.fillStyle = css(p.c.soft)
      ctx.beginPath(); ctx.moveTo(0, y(l.at)); ctx.lineTo(w, y(l.at)); ctx.stroke()
      ctx.font = `13px ${getComputedStyle(root).fontFamily}`
      ctx.fillText(l.label, 4, y(l.at) - 5)
    }
    // The line lifts where the logger was off, so gaps never look like readings.
    const paths = []
    let cur = null
    for (let i = lo; i <= hi; i++) {
      if (r.values[i] == null || (cur && t[i] - t[i - 1] > p.gap)) cur = null
      if (r.values[i] == null) continue
      if (!cur) paths.push((cur = []))
      cur.push(i)
    }
    if (r.area) {
      ctx.fillStyle = css(p.c.danger, 0.2)
      for (const s of paths) {
        ctx.beginPath(); ctx.moveTo(x(s[0]), y(min))
        s.forEach((i) => ctx.lineTo(x(i), y(r.values[i])))
        ctx.lineTo(x(s.at(-1)), y(min)); ctx.fill()
      }
    }
    ctx.strokeStyle = css(ink)
    ctx.lineWidth = 1.6
    ctx.lineJoin = "round"
    for (const s of paths) {
      ctx.beginPath()
      s.forEach((i, k) => (k ? ctx.lineTo(x(i), y(r.values[i])) : ctx.moveTo(x(i), y(r.values[i]))))
      if (s.length === 1) ctx.lineTo(x(s[0]) + 1, y(r.values[s[0]]))
      ctx.stroke()
    }
    // Flagged readings are ticks along the bottom edge, so they mark time without covering the line.
    if (r.flags) {
      ctx.fillStyle = css(p.c.caution)
      for (const i of p.d.flags ?? []) if (i >= lo && i <= hi) ctx.fillRect(x(i) - 1, h - 6, 2, 6)
    }
    if (p.cursor != null && r.values[p.cursor] != null) {
      ctx.beginPath(); ctx.arc(x(p.cursor), y(r.values[p.cursor]), 4.5, 0, 7)
      ctx.fillStyle = css(ink); ctx.fill()
      ctx.lineWidth = 2; ctx.strokeStyle = css(p.c.page); ctx.stroke()
    }
  }

  function drawAxis() {
    const [a, b] = bounds(), w = els.axis.clientWidth, t = p.d.times, [lo, hi] = inView()
    const steps = [1e3, 5e3, 15e3, 3e4, 6e4, 3e5, 9e5, 18e5, 36e5, 108e5, 216e5, 432e5, DAY, 2 * DAY, 5 * DAY, 7 * DAY, 14 * DAY, 30 * DAY]
    const step = steps.find((s) => (b - a) / s <= Math.max(2, w / 95)) ?? 60 * DAY
    const label = step >= DAY ? dayLabel : step < 6e4 ? secondLabel : (ms) => (ms % DAY ? clockLabel(ms) : dayLabel(ms))
    const placed = [], put = (ms, text, room) => {
      const x = xOf(ms) * w
      if (x < w * 0.03 || x > w * 0.97 || placed.some((q) => Math.abs(q.x - x) < Math.max(room, q.room))) return
      placed.push({ x, text, room })
    }
    // Where time was folded away, say when recording picked up again. Then fill in round times.
    const starts = [lo]
    for (let i = lo + 1; i <= hi; i++) if (t[i] - t[i - 1] > p.gap) starts.push(i)
    if (starts.length > 1) starts.slice(1).forEach((i) => put(t[i], `${dayLabel(t[i])}, ${clockLabel(t[i])}`, 105))
    starts.forEach((s, k) => {
      const end = t[(starts[k + 1] ?? hi + 1) - 1]
      for (let ms = Math.ceil(t[s] / step) * step; ms <= end; ms += step) put(ms, label(ms), 60)
    })
    els.axis.innerHTML = placed.map((q) => `<span style="left:${(q.x / w) * 100}%">${q.text}</span>`).join("")
  }

  function read() {
    const last = p.d.times.length - 1, i = p.cursor ?? last
    for (const { r, value } of p.rows) {
      let v = r.values[i]
      if (v == null && p.cursor == null) v = r.values.findLast((x) => x != null)
      value.innerHTML = v == null ? "<small>no reading</small>"
        : `${v.toLocaleString("en-US", { minimumFractionDigits: r.digits, maximumFractionDigits: r.digits })}<small>${r.unit === "%" ? "" : " "}${esc(r.unit)}</small>`
    }
    els.hair.style.display = p.cursor == null ? "none" : "block"
    if (p.cursor != null) {
      els.hair.style.left = xOf(p.d.times[i]) * 100 + "%"
      stamp.textContent = (p.gap < 6e4 ? fmtLive : fullTime)(p.d.times[i])
    }
    if (p.d.machine) {
      const risk = p.d.rows[0].values[i] / 100, { warn, high } = p.d.machine
      els.moment.textContent = fullTime(p.d.times[i])
      els.risk.textContent = `${Math.round(risk * 100)}% risk of failing in the next day`
      const paint = risk >= high ? p.c.danger : risk >= warn ? mix(p.c.caution, p.c.danger, ((risk - warn) / (high - warn)) * 0.2)
        : mix(p.c.enamel, p.c.caution, (risk / warn) ** 2 * 0.55)
      els.stage.style.setProperty("--paint", css(paint))
    }
  }
  const fmtLive = fmt({ month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })

  function draw() {
    p.rows.forEach(drawRow)
    read()
  }
  function setCursor(i) {
    if (p.cursor === i) return
    p.cursor = i
    draw()
  }
  function zoom(range) {
    p.range = range
    els.reset.classList.toggle("on", !!range)
    drawAxis()
    draw()
  }

  function light(key) {
    p.rows.forEach((row) => row.el.classList.toggle("lit", row.r.key === key))
    root.querySelectorAll(".stage .part").forEach((g) => g.classList.toggle("lit", !!key && g.classList.contains(key)))
    els.note.textContent = key ? p.d.machine.parts[key] : p.d.machine.note
  }

  function build(d) {
    els.wrap.classList.toggle("has-machine", !!d.machine)
    els.help.textContent = d.help
    els.strips.innerHTML = d.rows.map((r) => `<div class="strip${r.tall ? " tall" : ""}">
      <div class="label"><div class="name">${esc(r.name)}</div><div class="value num"></div><div class="usual"></div></div><canvas></canvas></div>`).join("")
    p.rows = [...els.strips.children].map((el, i) => ({ el, r: d.rows[i], canvas: $(el, "canvas"), value: $(el, ".value") }))
    if (d.machine) {
      els.stage.innerHTML = machineSVG()
      p.spin = spinner(els.stage)
      root.querySelectorAll(".stage .part").forEach((g) => {
        const key = [...g.classList].find((c) => d.machine.parts[c])
        g.onpointerenter = () => light(key)
        g.onpointerleave = () => light(null)
      })
      p.rows.forEach((row) => {
        if (!d.machine.parts[row.r.key]) return
        row.el.onpointerenter = () => light(row.r.key)
        row.el.onpointerleave = () => light(null)
      })
    }
  }

  const frac = (e) => { const b = els.over.getBoundingClientRect(); return clamp((e.clientX - b.left) / b.width, 0, 1) }
  const msAt = (x) => { const [a, b] = bounds(); return convert(p.u, p.d.times)(a + x * (b - a)) }
  els.over.onpointerdown = (e) => {
    if (e.button || e.pointerType !== "mouse") return
    els.over.setPointerCapture(e.pointerId)
    p.from = frac(e)
  }
  els.over.onpointermove = (e) => {
    const x = frac(e)
    setCursor(nearest(msAt(x)))
    if (p.d.machine) {
      const row = p.rows.find(({ el }) => { const b = el.getBoundingClientRect(); return e.clientY >= b.top && e.clientY < b.bottom })
      const key = row && p.d.machine.parts[row.r.key] ? row.r.key : null
      if (key !== p.lit) light((p.lit = key))
    }
    if (p.from != null) {
      els.brush.style.display = "block"
      els.brush.style.left = Math.min(x, p.from) * 100 + "%"
      els.brush.style.width = Math.abs(x - p.from) * 100 + "%"
    }
  }
  els.over.onpointerup = (e) => {
    if (p.from == null) return
    const a = Math.min(p.from, frac(e)), b = Math.max(p.from, frac(e))
    p.from = null
    els.brush.style.display = "none"
    const range = [msAt(a), msAt(b)]
    if (b - a > 0.015 && nearest(range[1]) - nearest(range[0]) >= 3) zoom(range)
  }
  els.over.onpointerleave = () => {
    if (p.from != null) return
    setCursor(null)
    if (p.d.machine) light((p.lit = null))
  }
  els.over.ondblclick = els.reset.onclick = () => zoom(null)
  els.over.onkeydown = (e) => {
    if (e.key === "Escape") return zoom(null)
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key]
    if (!step) return
    e.preventDefault()
    const [lo, hi] = inView()
    setCursor(clamp((p.cursor ?? hi) + step * (e.shiftKey ? 10 : 1), lo, hi))
  }
  els.over.onblur = () => setCursor(null)

  const resize = new ResizeObserver(() => { if (p.d) { drawAxis(); draw() } })
  resize.observe(els.paper)
  let last = performance.now()
  function frame(now) {
    p.raf = requestAnimationFrame(frame)
    const dt = Math.min(0.1, (now - last) / 1000)
    last = now
    if (!p.spin || calm()) return
    const i = p.cursor ?? p.d.times.length - 1, get = (k) => p.d.rows.find((r) => r.key === k)
    const rpm = get("rpm"), vib = get("vibration")
    p.spin(dt, rpm.values[i] ?? 0, vib.values[i] ?? 0, vib.usual, 1.1)
  }

  p.update = (component) => {
    const d = component.data, sig = d.id + d.rows.map((r) => r.key).join()
    const live = p.d && p.cursor != null ? p.d.times[p.cursor] : null
    if (sig !== p.sig) { p.range = null; p.cursor = null; els.reset.classList.remove("on") }
    p.d = d
    fold()
    if (sig !== p.sig) { build(d); p.sig = sig }
    else {
      p.rows.forEach((row, i) => (row.r = d.rows[i]))
      if (live != null) p.cursor = nearest(live) // keep reading the same moment as new samples arrive
    }
    p.rows.forEach(({ el, r }) => ($(el, ".usual").textContent = r.usual == null ? "" : `usually ${r.usual.toLocaleString("en-US", { maximumFractionDigits: r.digits })}`))
    p.c = Object.fromEntries(["ink", "soft", "page", "go", "caution", "danger", "enamel"].map((k) => [k, rgb(root, `var(--${k})`)]))
    if (d.machine) { light(null); if (!p.raf) p.raf = requestAnimationFrame(frame) }
    drawAxis()
    draw()
  }
  p.destroy = () => {
    cancelAnimationFrame(p.raf)
    resize.disconnect()
  }
  return p
}

export default function (component) {
  const { parentElement } = component
  let p = papers.get(parentElement)
  if (!p) papers.set(parentElement, (p = createPaper($(parentElement, ".root"))))
  p.update(component)
  return () => {
    p.destroy()
    papers.delete(parentElement)
  }
}
