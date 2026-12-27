// Shared by floor.js and strips.js. widgets.py puts this text in front of each file.

const $ = (root, sel) => root.querySelector(sel)
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c])
const DAY = 864e5

// Timestamps are plant-local wall time sent as if UTC, so always format them as UTC.
const fmt = (opts) => {
  const f = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...opts })
  return (ms) => f.format(ms)
}
const fullTime = fmt({ weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
const dayLabel = fmt({ month: "short", day: "numeric" })
const clockLabel = fmt({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
const secondLabel = fmt({ hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })

// Resolve any CSS color expression to [r, g, b] so canvases follow the light/dark theme.
function rgb(root, expr) {
  const probe = document.createElement("i")
  probe.style.color = expr
  root.appendChild(probe)
  const ctx = (rgb.ctx ??= document.createElement("canvas").getContext("2d", { willReadFrequently: true }))
  ctx.clearRect(0, 0, 1, 1)
  ctx.fillStyle = getComputedStyle(probe).color
  ctx.fillRect(0, 0, 1, 1)
  probe.remove()
  return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3)
}
const css = ([r, g, b], a = 1) => `rgba(${r},${g},${b},${a})`
const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t))

// A motor driving a pump. Each part that a sensor watches carries that sensor's name.
function machineSVG() {
  const fins = [32, 38, 44, 50, 56].map((y) => `<path d="M20 ${y}h48"/>`).join("")
  const blades = [0, 60, 120, 180, 240, 300]
    .map((a) => `<path transform="rotate(${a})" d="M0 0C3-6 9-9 15-7"/>`).join("")
  return `<svg class="unit" viewBox="0 0 160 88" aria-hidden="true">
    <path class="plate" d="M4 78h152v5H4z"/>
    <g class="shake">
      <path class="foot" d="M22 66h10v12H22zM56 66h10v12H56zM106 66h26v12h-26z"/>
      <g class="part temperature"><rect class="body" x="14" y="25" width="60" height="42" rx="3"/><g class="fins">${fins}</g></g>
      <rect class="body" x="7" y="29" width="8" height="34" rx="2"/>
      <g class="part power"><rect class="body" x="34" y="14" width="22" height="11" rx="1"/></g>
      <g class="part rpm"><rect class="steel" x="74" y="43" width="26" height="6"/><rect class="steel" x="78" y="37" width="8" height="18" rx="1"/></g>
      <g class="part vibration"><rect class="body" x="88" y="34" width="8" height="24" rx="1"/></g>
      <g class="part pressure"><path class="body" d="M128 8h16v40a25 25 0 1 1-16-23z"/><path class="body" d="M124 4h24v5h-24z"/></g>
      <circle class="eye" cx="119" cy="47" r="18"/>
      <g transform="translate(119 47)"><g class="wheel">${blades}<circle class="hub" r="3.5"/></g></g>
    </g>
  </svg>`
}

// Turn rpm and vibration into motion. 1500 rpm is drawn at about half a turn a second so the eye can follow it.
function spinner(el) {
  const wheel = $(el, ".wheel"), shake = $(el, ".shake")
  let angle = Math.random() * 360
  return (dt, rpm, vibration, usual, size = 1) => {
    angle = (angle + (rpm / 1500) * 190 * dt) % 360
    wheel.setAttribute("transform", `rotate(${angle.toFixed(1)})`)
    const throwPx = clamp((vibration / usual - 1.15) * 1.7, 0, 2.6) * size
    shake.setAttribute("transform", throwPx
      ? `translate(${((Math.random() - 0.5) * throwPx).toFixed(2)} ${((Math.random() - 0.5) * throwPx).toFixed(2)})` : "")
  }
}

// Size a canvas for the screen's pixel density and return a context in CSS pixels.
function fit(canvas) {
  const w = canvas.clientWidth, h = canvas.clientHeight, k = window.devicePixelRatio || 1
  if (canvas.width !== Math.round(w * k) || canvas.height !== Math.round(h * k)) {
    canvas.width = Math.round(w * k)
    canvas.height = Math.round(h * k)
  }
  const ctx = canvas.getContext("2d")
  ctx.setTransform(k, 0, 0, k, 0, 0)
  ctx.clearRect(0, 0, w, h)
  return [ctx, w, h]
}
