// The plant floor: every machine drawn live, plus a risk record you drag to move through time.
const floors = new WeakMap()

const bytes = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))

function headline(bad, warn, total) {
  const list = bad.length > 3 ? `${bad.slice(0, 2).join(", ")} and ${bad.length - 2} more`
    : bad.length === 3 ? `${bad[0]}, ${bad[1]} and ${bad[2]}` : bad.join(" and ")
  const title = bad.length ? `${list} ${bad.length > 1 ? "are" : "is"} likely to fail within a day`
    : warn ? "Nothing is about to fail" : "Every machine is running normally"
  const fine = total - bad.length - warn
  const sub = `${warn ? `${warn} ${warn > 1 ? "need" : "needs"} an inspection. ` : ""}${fine} of ${total} are running normally.`
  return [title, sub]
}

function createFloor(root) {
  const f = { t: 0, sel: 0, playing: false, moving: !calm(), token: null }
  const els = {}
  for (const c of ["title", "sub", "floor", "name", "say", "gauges", "open", "play", "when", "motion", "tape", "line", "mark", "peek", "days"])
    els[c] = $(root, "." + c)
  const canvas = $(root, ".tape canvas")
  const at = (arr, m, t) => arr[m * f.T + t]
  const real = (s, m, t) => s.min + (at(s.q, m, t) / 255) * (s.max - s.min)

  function theme() {
    f.c = { panel: rgb(root, "var(--panel)"), caution: rgb(root, "var(--caution)"), danger: rgb(root, "var(--danger)"), enamel: rgb(root, "var(--enamel)") }
  }
  function riskColor(r, base) {
    const { warn, high } = f.d
    if (r >= high) return f.c.danger
    if (r >= warn) return mix(f.c.caution, f.c.danger, ((r - warn) / (high - warn)) * 0.2)
    return mix(base, f.c.caution, (r / warn) ** 2 * 0.55)
  }

  function drawTape() {
    const M = f.d.ids.length, rowH = M > 40 ? 4 : 6
    canvas.style.height = M * rowH + "px"
    const img = new ImageData(f.T, M)
    for (let m = 0; m < M; m++) for (let t = 0; t < f.T; t++) {
      const r = at(f.risk, m, t) / 100
      img.data.set([...riskColor(r, f.c.panel), 255], (m * f.T + t) * 4)
    }
    const off = document.createElement("canvas")
    off.width = f.T
    off.height = M
    off.getContext("2d").putImageData(img, 0, 0)
    const [ctx, w, h] = fit(canvas)
    ctx.imageSmoothingEnabled = false
    ctx.drawImage(off, 0, 0, w, h)
    for (let m = 1; m < M; m++) ctx.clearRect(0, m * rowH - 1, w, 1)
    f.rowH = rowH
    // Date labels: as many as fit without touching
    const span = f.d.times[f.T - 1] - f.d.times[0]
    const step = Math.max(1, Math.ceil(span / DAY / Math.max(2, Math.floor(w / 84)))) * DAY
    let html = ""
    for (let ms = Math.ceil(f.d.times[0] / DAY) * DAY; ms <= f.d.times[f.T - 1]; ms += step) {
      const x = ((ms - f.d.times[0]) / (span || 1)) * 100
      if (x > 2 && x < 98) html += `<span style="left:${x}%">${dayLabel(ms)}</span>`
    }
    els.days.innerHTML = html
  }

  function showMachine() {
    const m = f.shown ?? f.sel, d = f.d, r = at(f.risk, m, f.t) / 100
    els.name.textContent = d.ids[m]
    const odd = at(f.odd, m, f.t)
    const verdict = r >= d.high ? "Likely to fail within a day." : r >= d.warn ? "Drifting. Plan an inspection."
      : odd ? "Low risk, but its readings look unusual." : "Running normally."
    els.say.innerHTML = `<b>${Math.round(r * 100)}% risk.</b> ${verdict}`
    els.gauges.innerHTML = d.sensors.map((s) => {
      const v = real(s, m, f.t), u = s.usual[m], pos = (x) => clamp(((x - s.min) / (s.max - s.min)) * 100, 0, 100)
      const lo = pos(u - s.spread), hi = pos(u + s.spread)
      return `<div class="gauge"><span>${esc(s.name)}</span><span class="num now">${v.toFixed(s.digits)} ${esc(s.unit)}</span>
        <div class="track" title="Usual: ${u.toFixed(s.digits)} ${esc(s.unit)}"><i class="usual" style="left:${lo}%;width:${hi - lo}%"></i><i class="pin" style="left:${pos(v)}%"></i></div></div>`
    }).join("")
    els.open.textContent = `Open ${d.ids[m]}`
    els.mark.style.top = m * f.rowH - 1 + "px"
    els.mark.style.height = f.rowH + 1 + "px"
    f.bays.forEach((b, i) => b.el.setAttribute("aria-pressed", i === f.sel))
  }

  function show() {
    const d = f.d, bad = [], M = d.ids.length
    let warn = 0
    for (let m = 0; m < M; m++) {
      const r = at(f.risk, m, f.t) / 100
      if (r >= d.high) bad.push([r, d.ids[m]])
      else if (r >= d.warn) warn++
      const b = f.bays[m]
      b.el.style.setProperty("--paint", css(riskColor(r, f.c.enamel)))
      b.pct.textContent = r >= d.warn ? Math.round(r * 100) + "%" : ""
      b.el.setAttribute("aria-label", `${d.ids[m]}, ${Math.round(r * 100)}% failure risk`)
    }
    bad.sort((a, b) => b[0] - a[0])
    const [title, sub] = headline(bad.map((b) => b[1]), warn, M)
    if (els.title.textContent !== title) els.title.textContent = title
    els.sub.textContent = sub
    els.when.textContent = fullTime(d.times[f.t])
    els.line.style.left = (f.t / Math.max(1, f.T - 1)) * 100 + "%"
    els.tape.setAttribute("aria-valuenow", f.t)
    els.tape.setAttribute("aria-valuetext", `${fullTime(d.times[f.t])}. ${title}`)
    showMachine()
  }

  // Tell Python the chosen hour once you stop moving, so the table below matches.
  function commit() {
    clearTimeout(f.wait)
    f.wait = setTimeout(() => {
      if (f.sent !== f.t) f.api.setStateValue("now", (f.sent = f.t))
    }, 350)
  }
  function go(t) {
    f.t = clamp(Math.round(t), 0, f.T - 1)
    show()
  }
  function play(on) {
    f.playing = on
    els.play.textContent = on ? "Pause" : "Play"
    if (on && f.t >= f.T - 1) go(0)
    f.head = f.t
    if (!on) commit()
  }

  function setup(d) {
    f.token = d.token
    f.T = d.times.length
    f.risk = bytes(d.risk)
    f.odd = bytes(d.odd)
    d.sensors.forEach((s) => (s.q = bytes(s.data)))
    els.floor.innerHTML = d.ids.map((id) =>
      `<button type="button" class="bay">${machineSVG()}<span class="tag num"><span class="id">${esc(id)}</span><span class="pct"></span></span></button>`).join("")
    f.bays = [...els.floor.children].map((el, i) => {
      el.onclick = () => { f.sel = i; f.shown = null; showMachine() }
      el.onpointerenter = (e) => { if (e.pointerType === "mouse") { f.shown = i; showMachine() } }
      el.onfocus = () => { f.shown = i; showMachine() }
      el.ondblclick = () => f.api.setTriggerValue("open", d.ids[i])
      return { el, pct: $(el, ".pct"), spin: spinner(el) }
    })
    els.floor.onpointerleave = () => { f.shown = null; showMachine() }
    f.t = f.sent = d.now
    let worst = 0
    d.ids.forEach((_, m) => { if (at(f.risk, m, f.t) > at(f.risk, worst, f.t)) worst = m })
    f.sel = worst
    f.shown = null
    els.tape.setAttribute("aria-valuemax", f.T - 1)
  }

  // Drag anywhere on the record to move time; a plain click also picks that machine's row.
  const spot = (e) => {
    const b = canvas.getBoundingClientRect()
    return [clamp((e.clientX - b.left) / b.width, 0, 1), clamp(Math.floor((e.clientY - b.top) / f.rowH), 0, f.d.ids.length - 1)]
  }
  els.tape.onpointerdown = (e) => {
    if (e.button) return
    els.tape.setPointerCapture(e.pointerId)
    if (f.playing) play(false)
    f.drag = e.clientX
    const [x, row] = spot(e)
    f.sel = row
    f.shown = null
    go(x * (f.T - 1))
  }
  els.tape.onpointermove = (e) => {
    const [x, row] = spot(e)
    if (f.drag != null) go(x * (f.T - 1))
    else { f.shown = row; showMachine() }
    const t = f.drag != null ? f.t : Math.round(x * (f.T - 1))
    els.peek.textContent = f.drag != null ? fullTime(f.d.times[t])
      : `${f.d.ids[row]}, ${fullTime(f.d.times[t])}: ${at(f.risk, row, t)}% risk`
    els.peek.style.left = clamp(x * 100, 12, 88) + "%"
    els.tape.classList.add("over")
  }
  els.tape.onpointerup = els.tape.onpointercancel = () => { if (f.drag != null) { f.drag = null; commit() } }
  els.tape.onpointerleave = () => { els.tape.classList.remove("over"); f.shown = null; showMachine() }
  els.tape.onkeydown = (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1, PageDown: -24, PageUp: 24, Home: -Infinity, End: Infinity }[e.key]
    if (step === undefined) return
    e.preventDefault()
    if (f.playing) play(false)
    go(f.t + (e.shiftKey ? step * 24 : step))
    commit()
  }
  els.play.onclick = () => play(!f.playing)
  els.motion.onclick = () => {
    f.moving = !f.moving
    els.motion.textContent = f.moving ? "Stop motion" : "Start motion"
    if (!f.moving) root.querySelectorAll(".shake").forEach((g) => g.removeAttribute("transform"))
  }
  els.motion.textContent = f.moving ? "Stop motion" : "Start motion"
  els.open.onclick = () => f.api.setTriggerValue("open", f.d.ids[f.shown ?? f.sel])

  let last = performance.now(), visible = true
  const eye = new IntersectionObserver(([e]) => (visible = e.isIntersecting))
  eye.observe(els.floor)
  const resize = new ResizeObserver(() => { if (f.d) { drawTape(); showMachine() } })
  resize.observe(els.tape)
  function frame(now) {
    f.raf = requestAnimationFrame(frame)
    const dt = Math.min(0.1, (now - last) / 1000)
    last = now
    if (!f.d) return
    if (f.playing) {
      f.head += dt * 30 // 30 hours of plant time a second
      if (f.head >= f.T - 1) { go(f.T - 1); play(false) } else if (Math.floor(f.head) !== f.t) go(Math.floor(f.head))
    }
    if (!f.moving || !visible) return
    const [rpm, vib] = [f.rpm, f.vib]
    f.bays.forEach((b, m) => b.spin(dt, rpm ? real(rpm, m, f.t) : 1500, vib ? real(vib, m, f.t) : 1, vib ? vib.usual[m] : 1))
  }
  f.raf = requestAnimationFrame(frame)

  f.update = (component) => {
    f.api = component
    const d = component.data
    const fresh = d.token !== f.token
    if (fresh) setup(d)
    else d.sensors.forEach((s, i) => (s.q = f.d.sensors[i].q))
    f.d = d
    f.rpm = d.sensors.find((s) => s.key === "rpm")
    f.vib = d.sensors.find((s) => s.key === "vibration")
    theme()
    drawTape()
    show()
  }
  f.destroy = () => {
    cancelAnimationFrame(f.raf)
    clearTimeout(f.wait)
    eye.disconnect()
    resize.disconnect()
  }
  return f
}

export default function (component) {
  const { parentElement } = component
  let f = floors.get(parentElement)
  if (!f) floors.set(parentElement, (f = createFloor($(parentElement, ".root"))))
  f.update(component)
  return () => {
    f.destroy()
    floors.delete(parentElement)
  }
}
