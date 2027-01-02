// The opening shot: starts on a CPU die and pulls back until the whole circuit board is in view.
// Plain WebGL2, no libraries. Everything is generated from a fixed seed, so it looks the same each time.
const SEEN = "opening-seen"
const SIZE = 48 // board width in world units; the CPU sits at 0,0
const MOVE = 5.2 // seconds of camera travel
const MAX_HOLD = 20 // never keep the app covered longer than this while it loads

function random(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
const mixN = (a, b, t) => a + (b - a) * t
const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t) }

// ---------------------------------------------------------------- the board
function buildBoard() {
  const rnd = random(11), N = 240, CELL = SIZE / N, taken = new Uint8Array(N * N) // 1 part, 2 trace
  const box = [], tube = [], ring = [], shade = [], silk = [], nets = []
  const at = (x, z) => {
    const i = Math.floor((x + SIZE / 2) / CELL), j = Math.floor((z + SIZE / 2) / CELL)
    return i < 0 || j < 0 || i >= N || j >= N ? -1 : j * N + i
  }
  const each = (x, z, w, d, fn) => {
    for (let a = x - w / 2; a <= x + w / 2; a += CELL) for (let b = z - d / 2; b <= z + d / 2; b += CELL) if (fn(at(a, b)) === false) return false
    return true
  }
  const free = (x, z, w, d) => each(x, z, w, d, (i) => i >= 0 && !taken[i])
  const claim = (x, z, w, d) => { each(x, z, w, d, (i) => { if (i >= 0) taken[i] = 1 }); shade.push([x, z, w, d]) }
  // x, y, z, width, height, depth, turn, r, g, b, gloss, glow
  const put = (list, x, y, z, w, h, d, c, gloss = 0.4, glow = 0, turn = 0) => list.push(x, y, z, w, h, d, turn, ...c, gloss, glow)
  const BLACK = [0.016, 0.02, 0.04], STEEL = [0.5, 0.6, 0.78], WHITE = [0.75, 0.85, 1], NAVY = [0.02, 0.06, 0.16]

  function chip(x, z, w, d, h = 0.42) {
    claim(x, z, w + 0.9, d + 0.9)
    put(box, x, 0.1, z, w, h, d, BLACK, 0.7)
    for (let a = -w / 2 + 0.16; a < w / 2 - 0.08; a += 0.2) for (const s of [-1, 1]) put(box, x + a, 0, z + s * (d / 2 + 0.14), 0.09, 0.16, 0.34, STEEL, 0.9)
    for (let a = -d / 2 + 0.16; a < d / 2 - 0.08; a += 0.2) for (const s of [-1, 1]) put(box, x + s * (w / 2 + 0.14), 0, z + a, 0.34, 0.16, 0.09, STEEL, 0.9)
    silk.push([x, z, w + 0.95, d + 0.95])
  }
  function capacitor(x, z, r, h) {
    claim(x, z, r * 2.3, r * 2.3)
    put(tube, x, 0, z, r * 2, h, r * 2, BLACK, 0.9)
    put(tube, x, h, z, r * 1.82, 0.03, r * 1.82, WHITE, 0.5)
    put(tube, x, 0.02, z, r * 2.12, 0.1, r * 2.12, NAVY, 0.6)
  }
  function coil(x, z, r) {
    claim(x, z, r * 2.3, r * 1.2)
    put(box, x, 0, z, r * 2.2, 0.08, r * 1.1, STEEL, 0.5)
    put(ring, x, r * 1.02, z, r, r, r, [0.12, 0.3, 0.55], 1)
  }
  function heatsink(x, z, w, d) {
    claim(x, z, w, d)
    put(box, x, 0, z, w, 0.35, d, [0.05, 0.16, 0.3], 0.6)
    for (let a = -w / 2 + 0.08; a < w / 2; a += 0.3) put(box, x + a, 0.35, z, 0.1, 1.25, d, [0.06, 0.22, 0.42], 0.8)
  }
  function memory(x, z, d) {
    claim(x, z, 0.8, d + 0.6)
    put(box, x, 0, z, 0.55, 0.5, d + 0.5, BLACK, 0.6)
    put(box, x, 0.4, z, 0.14, 2.1, d, NAVY, 0.5)
    for (let a = -d / 2 + 0.7; a < d / 2 - 0.4; a += 1.05) put(box, x, 0.95, z + a, 0.34, 1.05, 0.8, BLACK, 0.8)
    put(box, x, 2.5, z, 0.2, 0.1, d, [0.55, 0.16, 1], 0.2, 2.6)
  }
  function header(x, z, n) {
    claim(x, z, n * 0.34, 0.9)
    put(box, x, 0, z, n * 0.34, 0.3, 0.7, BLACK, 0.5)
    for (let i = 0; i < n; i++) put(box, x + (i - (n - 1) / 2) * 0.34, 0.3, z, 0.1, 1, 0.1, STEEL, 1)
  }
  function smd(x, z, cols, rows) {
    claim(x, z, cols * 0.42, rows * 0.6)
    for (let i = 0; i < cols; i++) for (let j = 0; j < rows; j++) {
      const a = x + (i - (cols - 1) / 2) * 0.42, b = z + (j - (rows - 1) / 2) * 0.6
      put(box, a, 0, b, 0.24, 0.14, 0.42, WHITE, 0.6)
      put(box, a, 0.01, b, 0.25, 0.15, 0.2, BLACK, 0.5)
    }
  }

  // The processor
  claim(0, 0, 6.6, 6.6)
  put(box, 0, 0, 0, 6.2, 0.22, 6.2, NAVY, 0.6)
  for (let a = -2.9; a <= 2.91; a += 0.2) for (const s of [-1, 1]) {
    put(box, a, 0.05, s * 3.2, 0.09, 0.12, 0.34, STEEL, 1)
    put(box, s * 3.2, 0.05, a, 0.34, 0.12, 0.09, STEEL, 1)
  }
  put(box, 0, 0.22, 0, 5.2, 0.38, 5.2, [0.3, 0.38, 0.52], 1)
  for (const s of [-1, 1]) {
    put(box, 0, 0.6, s * 2.32, 4.74, 0.06, 0.1, [0.5, 0.85, 1], 0, 4.5)
    put(box, s * 2.32, 0.6, 0, 0.1, 0.06, 4.74, [0.5, 0.85, 1], 0, 4.5)
  }

  // Parts placed by hand near the processor, where the camera ends up looking
  capacitor(-5.4, 3.5, 0.62, 1.9); capacitor(-4.0, 4.3, 0.68, 2.1); capacitor(5.0, -4.2, 0.55, 1.8); capacitor(6.3, -4.5, 0.55, 1.8)
  capacitor(4.1, 2.0, 0.3, 0.9); capacitor(-8.2, 6.6, 0.32, 1.5); capacitor(-1.6, 7.2, 0.32, 1.3)
  capacitor(-6.2, -7.8, 0.6, 1.9); capacitor(6.6, -9.4, 0.6, 1.9)
  coil(-8.6, 1.4, 0.95); coil(9.6, 1.0, 1.05); coil(-4.4, -3.6, 0.95)
  heatsink(-5.0, -5.9, 3, 2); chip(0.4, -5.3, 2, 1.4); chip(8.4, 5.4, 2.8, 2.6); chip(-6.4, 9.0, 2.5, 2.3)
  chip(7.6, -6.6, 2.8, 2.2); chip(-11.4, -5.4, 3.6, 2.6); chip(3.4, -8.6, 2.2, 1.5); header(4.6, 4.6, 9)
  claim(11.6, -2.6, 3, 2.6); put(box, 11.6, 0, -2.6, 2.7, 2.5, 2.3, BLACK, 0.5); put(box, 11.6, 2.5, -2.6, 2, 0.04, 1.5, [0.2, 0.5, 0.75], 0.8)
  for (let i = 0; i < 4; i++) memory(13 + i * 1.25, -12, 9)
  chip(-3.6, -10.6, 3.2, 1.2); heatsink(-13, -12, 4, 3)
  const spots = (tries, w, d, fn) => {
    for (let i = 0; i < tries; i++) {
      const x = (rnd() - 0.5) * (SIZE - 4), z = (rnd() - 0.62) * (SIZE - 6)
      if (Math.hypot(x, z) > 5.5 && free(x, z, w, d)) fn(x, z)
    }
  }
  spots(60, 4.4, 4, (x, z) => chip(x, z, 1.4 + rnd() * 1.9, 1.2 + rnd() * 1.5))
  spots(70, 2, 2, (x, z) => capacitor(x, z, 0.25 + rnd() * 0.4, 0.8 + rnd() * 1.3))
  spots(14, 3, 2, (x, z) => coil(x, z, 0.7 + rnd() * 0.3))

  // Wiring. First the processor's own pins, fanned out at 45 degrees.
  const blocked = (x, z, v) => { const i = at(x, z); return i < 0 || (taken[i] && taken[i] <= v) }
  const walk = (pts, fn) => {
    for (let k = 1; k < pts.length; k++) {
      const [ax, az] = pts[k - 1], [bx, bz] = pts[k], n = Math.max(1, Math.ceil(Math.hypot(bx - ax, bz - az) / 0.16))
      for (let i = k === 1 ? 0 : 1; i <= n; i++) if (fn(mixN(ax, bx, i / n), mixN(az, bz, i / n)) === false) return
    }
  }
  const lay = (raw, seed, limit) => {
    const pts = []
    walk(raw, (x, z) => { if (blocked(x, z, limit)) return false; pts.push([x, z]) })
    if (pts.length < 9) return false
    nets.push({ pts, seed })
    return pts
  }
  const claimNet = (pts) => pts && pts.forEach(([x, z]) => { const i = at(x, z); if (i >= 0 && !taken[i]) taken[i] = 2 })
  const fan = []
  for (let side = 0; side < 4; side++) for (let i = -13; i <= 13; i++) {
    const o = i * 0.215, m = Math.abs(o), bend = 0.5 + (2.9 - m) * 0.95, shift = m * 1.25, far = 7 + rnd() * 13
    const local = [[o, 3.45], [o, 3.45 + bend], [o + Math.sign(o) * shift, 3.45 + bend + shift], [o + Math.sign(o) * shift, 3.45 + far]]
    const turn = [([a, b]) => [a, b], ([a, b]) => [b, a], ([a, b]) => [a, -b], ([a, b]) => [-b, a]][side]
    fan.push(lay(local.map(turn), rnd() * 0.8, 1))
  }
  fan.forEach(claimNet)
  // Then ribbons of parallel traces
  const D8 = [[1, 0], [0.7071, 0.7071], [0, 1], [-0.7071, 0.7071], [-1, 0], [-0.7071, -0.7071], [0, -1], [0.7071, -0.7071]]
  const spine = (legs, long) => {
    let d = Math.floor(rnd() * 8), p = [(rnd() - 0.5) * SIZE, (rnd() - 0.6) * SIZE]
    const pts = [p], dirs = []
    for (let i = 0; i < legs; i++) {
      const len = 0.8 + rnd() * long
      p = [p[0] + D8[d][0] * len, p[1] + D8[d][1] * len]
      pts.push(p); dirs.push(D8[d])
      d = (d + (rnd() < 0.5 ? 1 : 7)) % 8
    }
    return [pts, dirs]
  }
  for (let i = 0; i < 900; i++) {
    const lanes = i < 420 ? 3 + Math.floor(rnd() * 5) : 1, [pts, dirs] = spine(2 + Math.floor(rnd() * 3), i < 420 ? 5 : 3.2)
    const made = [], seed = rnd() * 0.8
    for (let k = 0; k < lanes; k++) {
      const o = (k - (lanes - 1) / 2) * 0.3
      const lane = pts.map((q, j) => {
        const a = dirs[Math.max(0, j - 1)], b = dirs[Math.min(dirs.length - 1, j)], n = [-(a[1] + b[1]), a[0] + b[0]], s = o / (1 + a[0] * b[0] + a[1] * b[1])
        return [q[0] + n[0] * s, q[1] + n[1] * s]
      })
      made.push(lay(lane, lanes > 1 ? seed : rnd() * 0.8, 2))
    }
    made.forEach(claimNet)
  }
  spots(420, 2.3, 1.5, (x, z) => smd(x, z, 1 + Math.floor(rnd() * 5), 1 + Math.floor(rnd() * 2)))
  return { box, tube, ring, shade, silk, nets }
}

// Red: brightness. Green/red: distance along the wire. Blue/red: which wire (1 means printed label).
function boardTexture(board, px) {
  const c = document.createElement("canvas"); c.width = c.height = px
  const g = c.getContext("2d"), k = px / SIZE, X = (v) => (v + SIZE / 2) * k
  g.fillStyle = "#000"; g.fillRect(0, 0, px, px)
  g.lineCap = "round"
  for (const { pts, seed } of board.nets) {
    let run = Math.hypot(...pts[0])
    g.lineWidth = 0.075 * k
    for (let i = 3; i < pts.length + 2; i += 3) {
      const a = pts[i - 3], b = pts[Math.min(i, pts.length - 1)]
      run += Math.hypot(b[0] - a[0], b[1] - a[1])
      g.strokeStyle = `rgb(255,${Math.min(255, (run / 40) * 255) | 0},${(seed * 255) | 0})`
      g.beginPath(); g.moveTo(X(a[0]), X(a[1])); g.lineTo(X(b[0]), X(b[1])); g.stroke()
    }
    const e = pts.at(-1)
    g.beginPath(); g.arc(X(e[0]), X(e[1]), 0.12 * k, 0, 7)
    g.fillStyle = g.strokeStyle; g.fill()
    g.beginPath(); g.arc(X(e[0]), X(e[1]), 0.05 * k, 0, 7)
    g.fillStyle = "#000"; g.fill()
  }
  g.strokeStyle = "rgb(150,0,150)"; g.lineWidth = 0.05 * k
  for (const [x, z, w, d] of board.silk) g.strokeRect(X(x - w / 2), X(z - d / 2), w * k, d * k)
  return c
}

function shadowTexture(board) {
  const c = document.createElement("canvas"); c.width = c.height = 1024
  const g = c.getContext("2d"), k = 1024 / SIZE
  g.fillStyle = "#fff"; g.fillRect(0, 0, 1024, 1024)
  g.fillStyle = "#000"; g.shadowColor = "#000"; g.shadowBlur = 14
  for (const [x, z, w, d] of board.shade) g.fillRect((x - w * 0.42 + SIZE / 2) * k, (z - d * 0.42 + SIZE / 2) * k, w * 0.84 * k, d * 0.84 * k)
  return c
}

function dieTexture() {
  const P = 2048, H = P / 2, c = document.createElement("canvas"); c.width = c.height = P
  const g = c.getContext("2d"), rnd = random(5)
  g.fillStyle = "#01060f"; g.fillRect(0, 0, P, P)
  const quarter = document.createElement("canvas"); quarter.width = quarter.height = H
  const q = quarter.getContext("2d"), S = 32
  for (let i = 0; i < 190; i++) {
    const x = Math.floor(rnd() * 32) * S, y = Math.floor(rnd() * 32) * S, bright = 0.25 + rnd() * 0.75
    if (rnd() < 0.3) {
      q.fillStyle = `rgba(20,${120 + rnd() * 90},255,${bright * 0.5})`
      q.fillRect(x, y, S * (1 + Math.floor(rnd() * 3)), S * (0.5 + Math.floor(rnd() * 2)))
    }
    q.strokeStyle = rnd() < 0.16 ? `rgba(170,90,255,${bright})` : `rgba(70,${180 + rnd() * 60},255,${bright})`
    q.lineWidth = rnd() < 0.2 ? 7 : 3.5
    let a = x, b = y, across = rnd() < 0.5
    q.beginPath(); q.moveTo(a, b)
    for (let j = 0; j < 5; j++) {
      const step = (1 + Math.floor(rnd() * 4)) * S * (rnd() < 0.5 ? -1 : 1)
      if (across) a += step; else b += step
      across = !across
      q.lineTo(a, b)
    }
    q.stroke()
  }
  for (const [sx, sy] of [[1, 1], [-1, 1], [1, -1], [-1, -1]]) { g.setTransform(sx, 0, 0, sy, H, H); g.drawImage(quarter, 0, 0) }
  return c
}

// ---------------------------------------------------------------- shapes: [position, normal] per vertex
function meshes() {
  const box = [], tube = [], ring = []
  const quad = (out, a, b, c, d, n) => [a, b, c, a, c, d].forEach((p) => out.push(...p, ...n))
  const h = 0.5
  quad(box, [-h, 1, h], [h, 1, h], [h, 1, -h], [-h, 1, -h], [0, 1, 0])
  quad(box, [-h, 0, h], [h, 0, h], [h, 1, h], [-h, 1, h], [0, 0, 1])
  quad(box, [h, 0, -h], [-h, 0, -h], [-h, 1, -h], [h, 1, -h], [0, 0, -1])
  quad(box, [h, 0, h], [h, 0, -h], [h, 1, -h], [h, 1, h], [1, 0, 0])
  quad(box, [-h, 0, -h], [-h, 0, h], [-h, 1, h], [-h, 1, -h], [-1, 0, 0])
  const K = 28
  for (let i = 0; i < K; i++) {
    const a = (i / K) * 2 * Math.PI, b = ((i + 1) / K) * 2 * Math.PI
    const A = [Math.cos(a) / 2, Math.sin(a) / 2], B = [Math.cos(b) / 2, Math.sin(b) / 2]
    for (const [p, y] of [[A, 0], [A, 1], [B, 1], [A, 0], [B, 1], [B, 0]]) tube.push(p[0], y, p[1], p[0] * 2, 0, p[1] * 2)
    tube.push(0, 1, 0, 0, 1, 0, B[0], 1, B[1], 0, 1, 0, A[0], 1, A[1], 0, 1, 0)
  }
  // A coil: a ring standing upright whose thickness ripples like wound wire
  const U = 132, V = 10
  const point = (i, j) => {
    const u = (i / U) * 2 * Math.PI, v = (j / V) * 2 * Math.PI, r = 0.3 + 0.045 * Math.cos(u * 22)
    const n = [Math.cos(u) * Math.cos(v), Math.sin(u) * Math.cos(v), Math.sin(v)], slope = Math.sin(u * 22) * 0.9
    return [Math.cos(u) * 0.68 + n[0] * r, Math.sin(u) * 0.68 + n[1] * r, n[2] * r * 1.3, n[0] - Math.sin(u) * slope, n[1] + Math.cos(u) * slope, n[2]]
  }
  for (let i = 0; i < U; i++) for (let j = 0; j < V; j++)
    for (const [a, b] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) ring.push(...point(i + a, j + b))
  return { box, tube, ring }
}

const SCENE_VS = `#version 300 es
layout(location=0) in vec3 p; layout(location=1) in vec3 n;
layout(location=2) in vec3 iPos; layout(location=3) in vec3 iSize; layout(location=4) in float iTurn;
layout(location=5) in vec3 iCol; layout(location=6) in vec2 iMat;
uniform mat4 view;
out vec3 wp, nn, col, loc, size; out vec2 mat;
void main() {
  wp = p * iSize + iPos; nn = n / max(iSize, vec3(.001)) ; nn = normalize(nn * (dot(iSize, vec3(.333))));
  col = iCol; mat = iMat; loc = p; size = iSize;
  gl_Position = view * vec4(wp, 1.);
}`
const SCENE_FS = `#version 300 es
precision highp float;
in vec3 wp, nn, col, loc, size; in vec2 mat;
uniform vec3 eye; uniform float time, wave; uniform int mode;
uniform sampler2D art, shade;
out vec4 o;
const vec3 BLUE = vec3(.02, .36, 1.), CYAN = vec3(.15, .78, 1.), PURPLE = vec3(.46, .08, 1.);
void main() {
  vec3 N = normalize(nn), V = normalize(eye - wp);
  float r = length(wp.xz), on = smoothstep(wave, wave - 5., r);
  vec3 base = col, glow = col * mat.y * (mat.y > 3. ? 1. : on);
  float gloss = mat.x, ao = 1.;
  if (mode == 1) { vec3 t = texture(art, loc.xz + .5).rgb; base = vec3(.004, .01, .03); gloss = .7;
    float sweep = .75 + .25 * sin(time * 2.2 - length(loc.xz) * 9.); glow = t * t * 1.9 * sweep; }
  if (mode == 2) {
    vec3 t = texture(art, wp.xz / ${SIZE}. + .5).rgb;
    float lit = t.r, run = t.g / max(t.r, .02), id = t.b / max(t.r, .02);
    ao = texture(shade, wp.xz / ${SIZE}. + .5).r;
    base = vec3(.004, .009, .026); gloss = .55;
    if (id > .92) glow = vec3(.3, .42, .62) * lit * .5;
    else {
      vec3 wire = mix(mix(CYAN, BLUE, smoothstep(3., 9., r)), PURPLE, smoothstep(.45, .6, id) * smoothstep(4., 10., r));
      float p = fract(run * 3.2 - time * .5 + id * 23.);
      float pulse = exp(-(1. - p) * 26.);
      float front = exp(-pow((r - wave + 2.) * .7, 2.));
      glow = wire * lit * (.05 + on * (.42 + pulse * 7.) + front * 1.6);
    }
    glow *= mix(.25, 1., ao);
  }
  // Light from the processor, plus purple from behind and blue from the side
  vec3 L = vec3(0., 1.7, 0.) - wp; float d = length(L); L /= d;
  vec3 light = CYAN * 5. / (1. + d * d * .16) * max(dot(N, L), 0.) * smoothstep(1., 6., wave);
  vec3 P = normalize(vec3(-.45, .55, -.75)), S = normalize(vec3(.8, .6, .35));
  light += PURPLE * .9 * max(dot(N, P), 0.) + vec3(.1, .35, .8) * 1.1 * max(dot(N, S), 0.);
  light += mix(vec3(.02, .03, .09), vec3(.1, .2, .48), N.y * .5 + .5);
  vec3 c = base * light * ao;
  float k = mix(12., 90., gloss);
  c += (PURPLE * (mode == 2 ? .22 : 1.5) * pow(max(dot(N, normalize(P + V)), 0.), k) + vec3(.35, .7, 1.) * 1.3 * pow(max(dot(N, normalize(S + V)), 0.), k)) * gloss * ao;
  float rim = pow(1. - max(dot(N, V), 0.), 4.);
  vec3 R = reflect(-V, N);
  c += mix(vec3(.01, .03, .1), vec3(.06, .2, .5), smoothstep(-.1, .7, R.y)) * (rim * .9 + .09) * gloss * ao;
  if (mode == 0 && mat.y == 0. && size.y > .3) { // catch light along box edges
    vec3 e = (.5 - abs(vec3(loc.x, loc.y - .5, loc.z))) * size;
    float m = min(max(e.x, e.y), min(max(e.y, e.z), max(e.x, e.z)));
    c += vec3(.1, .4, .85) * smoothstep(.05, .0, m) * .5;
  }
  c += glow;
  float far = length(eye - wp);
  c = mix(c, vec3(.006, .004, .022), smoothstep(22., 52., far));
  o = vec4(c, far);
}`
const QUAD_VS = `#version 300 es
out vec2 uv; void main() { uv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(uv * 2. - 1., 0., 1.); }`
const BLUR_FS = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D src; uniform vec2 dir; uniform float cut; out vec4 o;
void main() {
  vec4 s = vec4(0.); float w = 0.;
  for (int i = -6; i <= 6; i++) { float k = exp(-float(i * i) / 14.); vec3 c = min(texture(src, uv + dir * float(i)).rgb, vec3(12.));
    s.rgb += max(c - cut, 0.) * k; w += k; }
  o = vec4(s.rgb / w, 1.);
}`
const FINAL_FS = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D sharp, soft, near, wide; uniform float focus, aspect; out vec4 o;
void main() {
  vec4 s = texture(sharp, uv);
  float off = clamp(abs(s.a - focus) / focus * 1.7 - .42, 0., 1.);
  vec3 c = mix(s.rgb, texture(soft, uv).rgb, off);
  c += texture(near, uv).rgb * .5 + texture(wide, uv).rgb * .6;
  vec2 q = (uv - .5) * vec2(min(aspect, 1.5), 1.);
  c *= 1. - smoothstep(.35, 1.05, length(q)) * .75;
  c = (c * (2.51 * c + .03)) / (c * (2.43 * c + .59) + .14);
  c = pow(clamp(c, 0., 1.), vec3(1. / 2.1));
  float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
  o = vec4(c + (n - .5) / 200., 1.);
}`

// ---------------------------------------------------------------- drawing
function createScene(canvas) {
  const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, powerPreference: "high-performance" })
  if (!gl) return null
  const deep = gl.getExtension("EXT_color_buffer_float") || gl.getExtension("EXT_color_buffer_half_float")
  const FORMAT = deep ? gl.RGBA16F : gl.RGBA8, aniso = gl.getExtension("EXT_texture_filter_anisotropic")

  const program = (vs, fs) => {
    const p = gl.createProgram()
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(type)
      gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(p, s)
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s))
    }
    gl.linkProgram(p)
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p))
    const found = {}
    return { p, u: (n) => (n in found ? found[n] : (found[n] = gl.getUniformLocation(p, n))) }
  }
  const scene = program(SCENE_VS, SCENE_FS), blur = program(QUAD_VS, BLUR_FS), final = program(QUAD_VS, FINAL_FS)

  const board = buildBoard(), shape = meshes()
  const upload = (source) => {
    const t = gl.createTexture()
    gl.bindTexture(gl.TEXTURE_2D, t)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, source)
    gl.generateMipmap(gl.TEXTURE_2D)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
    if (aniso) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 8)
    return t
  }
  const wires = upload(boardTexture(board, Math.min(4096, gl.getParameter(gl.MAX_TEXTURE_SIZE))))
  const shadows = upload(shadowTexture(board)), die = upload(dieTexture())

  const batch = (vertices, instances) => {
    const vao = gl.createVertexArray()
    gl.bindVertexArray(vao)
    const fill = (data, layout, stride, divisor) => {
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW)
      for (const [loc, n, offset] of layout) {
        gl.enableVertexAttribArray(loc)
        gl.vertexAttribPointer(loc, n, gl.FLOAT, false, stride * 4, offset * 4)
        gl.vertexAttribDivisor(loc, divisor)
      }
    }
    fill(vertices, [[0, 3, 0], [1, 3, 3]], 6, 0)
    fill(instances, [[2, 3, 0], [3, 3, 3], [4, 1, 6], [5, 3, 7], [6, 2, 10]], 12, 1)
    return { vao, n: vertices.length / 6, count: instances.length / 12 }
  }
  const one = (x, y, z, w, h, d) => [x, y, z, w, h, d, 0, 0, 0, 0, 0.5, 0]
  const parts = [[batch(shape.box, board.box), 0], [batch(shape.tube, board.tube), 0], [batch(shape.ring, board.ring), 0],
    [batch(shape.box, one(0, 0.58, 0, 4.56, 0.05, 4.56)), 1], [batch(shape.box, one(0, -0.3, 0, SIZE, 0.3, SIZE)), 2]]
  const empty = gl.createVertexArray()

  let W = 0, H = 0, ms, targets = []
  const target = (w, h) => {
    const t = gl.createTexture(), f = gl.createFramebuffer()
    gl.bindTexture(gl.TEXTURE_2D, t)
    gl.texStorage2D(gl.TEXTURE_2D, 1, FORMAT, w, h)
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v)
    gl.bindFramebuffer(gl.FRAMEBUFFER, f)
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0)
    return { t, f, w, h }
  }
  function resize() {
    const ratio = Math.min(devicePixelRatio || 1, Math.sqrt(2.3e6 / (innerWidth * innerHeight)))
    const w = Math.max(2, Math.round(innerWidth * ratio)), h = Math.max(2, Math.round(innerHeight * ratio))
    if (w === W && h === H) return
    W = canvas.width = w; H = canvas.height = h
    targets.forEach((x) => { gl.deleteTexture(x.t); gl.deleteFramebuffer(x.f) })
    if (ms) { gl.deleteFramebuffer(ms.f); ms.r.forEach((r) => gl.deleteRenderbuffer(r)) }
    const samples = Math.min(4, gl.getInternalformatParameter(gl.RENDERBUFFER, FORMAT, gl.SAMPLES)?.[0] ?? 0)
    ms = { f: gl.createFramebuffer(), r: [gl.createRenderbuffer(), gl.createRenderbuffer()] }
    gl.bindFramebuffer(gl.FRAMEBUFFER, ms.f);
    [[FORMAT, gl.COLOR_ATTACHMENT0], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]].forEach(([format, slot], i) => {
      gl.bindRenderbuffer(gl.RENDERBUFFER, ms.r[i])
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, format, W, H)
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, slot, gl.RENDERBUFFER, ms.r[i])
    })
    const q = (n) => [Math.max(1, W >> n), Math.max(1, H >> n)]
    targets = [target(W, H), target(...q(1)), target(...q(1)), target(...q(2)), target(...q(2)), target(...q(4)), target(...q(4))]
  }
  const bind = (unit, t) => { gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t) }
  const spread = (from, tmp, to, step, cut) => {
    gl.useProgram(blur.p)
    gl.uniform1i(blur.u("src"), 0)
    for (const [a, b, dx, dy, c] of [[from, tmp, step / to.w, 0, cut], [tmp, to, 0, step / to.h, 0]]) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, b.f); gl.viewport(0, 0, b.w, b.h)
      bind(0, a.t); gl.uniform2f(blur.u("dir"), dx, dy); gl.uniform1f(blur.u("cut"), c)
      gl.drawArrays(gl.TRIANGLES, 0, 3)
    }
  }

  function camera(t) {
    const x = Math.min(1, t / MOVE), u = x * x * x * (x * (x * 6 - 15) + 10), drift = Math.max(0, t - MOVE * 0.8)
    const aspect = W / H, end = 21 * Math.max(1, Math.sqrt(1.35 / aspect))
    const D = 1.9 * Math.pow(end / 1.9, u) + drift * 0.16
    const pitch = mixN(1.55, 0.6, smooth(0.42, 1, u)), yaw = mixN(-0.95, 0, smooth(0, 0.95, u)) + drift * 0.012
    const T = [mixN(0.5, 0, u), mixN(0.6, 0, u), mixN(0.35, -0.9, u)]
    const back = [Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch)]
    const eye = T.map((v, i) => v + back[i] * D)
    const right = [Math.cos(yaw), 0, -Math.sin(yaw)]
    const up = [back[1] * right[2] - back[2] * right[1], back[2] * right[0] - back[0] * right[2], back[0] * right[1] - back[1] * right[0]]
    const f = 1 / Math.tan(0.34), n = Math.min(0.2, D * 0.1), far = 120, dot = (a) => -(a[0] * eye[0] + a[1] * eye[1] + a[2] * eye[2])
    const A = (far + n) / (n - far), B = (2 * far * n) / (n - far), rows = [right, up, back], m = new Float32Array(16)
    for (let c = 0; c < 4; c++) {
      const v = rows.map((r) => (c < 3 ? r[c] : dot(r)))
      m[c * 4] = (v[0] * f) / aspect; m[c * 4 + 1] = v[1] * f; m[c * 4 + 2] = v[2] * A + (c === 3 ? B : 0); m[c * 4 + 3] = -v[2]
    }
    return { m, eye, D, wave: 2.5 + 40 * smooth(0.3, 1.15, t / MOVE) }
  }

  return {
    draw(t) {
      resize()
      const cam = camera(t), [full, half, halfTmp, near, nearTmp, wide, wideTmp] = targets
      gl.bindFramebuffer(gl.FRAMEBUFFER, ms.f); gl.viewport(0, 0, W, H)
      gl.enable(gl.DEPTH_TEST); gl.clearColor(0.006, 0.004, 0.022, 60); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      gl.useProgram(scene.p)
      gl.uniformMatrix4fv(scene.u("view"), false, cam.m)
      gl.uniform3fv(scene.u("eye"), cam.eye); gl.uniform1f(scene.u("time"), t); gl.uniform1f(scene.u("wave"), cam.wave)
      gl.uniform1i(scene.u("art"), 0); gl.uniform1i(scene.u("shade"), 1)
      bind(1, shadows)
      for (const [b, mode] of parts) {
        bind(0, mode === 1 ? die : wires)
        gl.uniform1i(scene.u("mode"), mode)
        gl.bindVertexArray(b.vao)
        gl.drawArraysInstanced(gl.TRIANGLES, 0, b.n, b.count)
      }
      gl.disable(gl.DEPTH_TEST)
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, ms.f); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, full.f)
      gl.blitFramebuffer(0, 0, W, H, 0, 0, W, H, gl.COLOR_BUFFER_BIT, gl.NEAREST)
      gl.bindVertexArray(empty)
      spread(full, halfTmp, half, 0.7, 0)
      spread(half, nearTmp, near, 1, 0.5)
      spread(near, wideTmp, wide, 1.3, 0)
      gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H)
      gl.useProgram(final.p);
      [["sharp", full], ["soft", half], ["near", near], ["wide", wide]].forEach(([name, x], i) => { bind(i, x.t); gl.uniform1i(final.u(name), i) })
      gl.uniform1f(final.u("focus"), cam.D); gl.uniform1f(final.u("aspect"), W / H)
      gl.drawArrays(gl.TRIANGLES, 0, 3)
    },
    stop: () => gl.getExtension("WEBGL_lose_context")?.loseContext(),
  }
}

// ---------------------------------------------------------------- playing it
let playing = false
function play() {
  if (playing) return
  playing = true
  const el = document.createElement("div")
  el.id = "opening"
  el.innerHTML = `<style>
    #opening { position: fixed; inset: 0; z-index: 1000000; background: #000; color: #eef1ff; transition: opacity .8s ease; overflow: hidden; }
    #opening canvas { width: 100%; height: 100%; display: block; }
    #opening p { position: absolute; left: clamp(20px, 5vw, 72px); bottom: clamp(24px, 6vh, 64px); margin: 0; max-width: 9em;
      font: 600 clamp(2.1rem, 5.4vw, 4.6rem)/1 Bahnschrift, 'DIN Alternate', 'Arial Narrow', sans-serif; letter-spacing: -.01em;
      text-shadow: 0 0 40px #000, 0 2px 18px #000; opacity: 0; transition: opacity 1s ease; }
    #opening.named p { opacity: 1; }
    #opening button { position: absolute; right: clamp(20px, 5vw, 72px); bottom: clamp(24px, 6vh, 64px); cursor: pointer; color: #fff;
      font: 400 15px 'Segoe UI Variable Text', 'Segoe UI', system-ui, sans-serif; background: #0e0f1ccc; border: 1px solid #4a4d7a; border-radius: 8px; padding: 9px 18px; }
    #opening button:hover { border-color: #a855f7; }
    #opening button:focus-visible { outline: 2px solid #38b6ff; outline-offset: 3px; }
  </style><canvas aria-hidden="true"></canvas><p>Predictive Maintenance</p><button type="button">Skip</button>`
  document.body.appendChild(el)
  let scene = null, raf = 0, t = 0, last = 0, leaving = false
  const remove = () => {
    cancelAnimationFrame(raf)
    clearTimeout(limit)
    scene?.stop()
    el.remove()
    removeEventListener("keydown", onKey, true)
    playing = false
  }
  const leave = () => {
    if (leaving) return
    leaving = true
    el.style.opacity = 0
    el.style.pointerEvents = "none"
    setTimeout(remove, 850)
  }
  const onKey = (e) => { if (["Escape", "Enter", " "].includes(e.key)) { e.preventDefault(); e.stopPropagation(); leave() } }
  addEventListener("keydown", onKey, true)
  el.onclick = leave
  const limit = setTimeout(leave, MAX_HOLD * 1000) // real time, so a slow computer or a background tab is never stuck here
  const ready = () => document.querySelector('[data-testid="stApp"]')?.getAttribute("data-test-script-state") !== "running"
  const frame = (now) => {
    raf = requestAnimationFrame(frame)
    t += Math.min(0.1, last ? (now - last) / 1000 : 0)
    last = now
    scene.draw(t)
    if (t > MOVE * 0.72) el.classList.add("named")
    // Hold the last shot, still moving, until the page underneath has finished loading.
    if (t > MOVE + 0.9 && ready()) leave()
  }
  // Let the black cover paint before the heavier setup work starts.
  requestAnimationFrame(() => setTimeout(() => {
    try {
      scene = createScene($(el, "canvas"))
    } catch (e) {
      console.warn("Opening skipped:", e)
    }
    if (!scene) return remove()
    raf = requestAnimationFrame(frame)
  }))
}

let asked = 0
export default function (component) {
  const again = component.data.replay > asked
  asked = component.data.replay
  let seen = false
  try { seen = !!sessionStorage.getItem(SEEN); sessionStorage.setItem(SEEN, "1") } catch {}
  if (again || (!seen && !calm())) play()
}
