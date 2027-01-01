const soundPatterns = {
  glint: [
    {
      hz: 2270,
      to: 2080,
      ms: 30,
      gain: 0.04,
      atk: 1,
      glide: 10,
    },
    {
      hz: 3370,
      to: 3100,
      ms: 26,
      gain: 0.032,
      atk: 1,
    },
    {
      hz: 4200,
      ms: 18,
      gain: 0.04,
      noise: `bandpass`,
      q: 1.2,
      atk: 1,
    },
    {
      hz: 520,
      to: 420,
      ms: 30,
      gain: 0.0096,
      atk: 1,
    },
  ],
  clack: [
    {
      hz: 2600,
      ms: 5,
      gain: 0.19,
      noise: `bandpass`,
      q: 0.5,
      atk: 0.5,
    },
    {
      hz: 75,
      to: 48,
      ms: 48,
      gain: 0.071,
      at: 2,
      atk: 2,
      glide: 12,
    },
    {
      hz: 55,
      ms: 48,
      gain: 0.026,
      at: 3,
      atk: 3,
    },
    {
      hz: 2800,
      ms: 5,
      gain: 0.19,
      noise: `bandpass`,
      q: 0.5,
      at: 106,
      atk: 0.5,
    },
    {
      hz: 75,
      to: 48,
      ms: 48,
      gain: 0.077,
      at: 108,
      atk: 2,
      glide: 12,
    },
    {
      hz: 55,
      ms: 48,
      gain: 0.03,
      at: 110,
      atk: 3,
    },
  ],
  dial: [
    {
      hz: 900,
      to: 1800,
      glide: 600,
      ms: 718,
      gain: 0.076,
      noise: `bandpass`,
      q: 2,
      atk: 150,
      lin: true,
    },
    {
      hz: 200,
      to: 500,
      glide: 600,
      ms: 744,
      gain: 0.057,
      noise: `lowpass`,
      q: 0.7,
      atk: 150,
      lin: true,
    },
    {
      hz: 2600,
      to: 3600,
      glide: 600,
      ms: 737,
      gain: 0.019,
      noise: `bandpass`,
      q: 4,
      atk: 150,
      lin: true,
    },
  ],
  crinkle: [
    {
      hz: 3400,
      ms: 22,
      gain: 0.05,
      at: 0,
      q: 2,
      noise: `bandpass`,
      atk: 1,
    },
    {
      hz: 2600,
      ms: 18,
      gain: 0.04,
      at: 34,
      q: 2,
      noise: `bandpass`,
      atk: 1,
    },
    {
      hz: 4200,
      ms: 16,
      gain: 0.035,
      at: 61,
      q: 2,
      noise: `bandpass`,
      atk: 1,
    },
    {
      hz: 3e3,
      ms: 24,
      gain: 0.045,
      at: 92,
      q: 2,
      noise: `bandpass`,
      atk: 1,
    },
  ],
  toss: [
    {
      hz: 1100,
      to: 520,
      ms: 170,
      gain: 0.03,
      q: 0.8,
      noise: `bandpass`,
      atk: 40,
      lin: true,
    },
  ],
  till: [
    {
      hz: 45,
      to: 32,
      ms: 135,
      gain: 0.05,
      atk: 70,
      lin: true,
    },
    {
      hz: 3200,
      ms: 110,
      gain: 0.04,
      noise: `bandpass`,
      q: 0.6,
      at: 50,
      atk: 25,
      lin: true,
    },
    {
      hz: 5e3,
      ms: 600,
      gain: 0.012,
      noise: `bandpass`,
      q: 2,
      at: 100,
      atk: 10,
    },
    {
      hz: 5300,
      ms: 1e3,
      gain: 0.011,
      at: 95,
      atk: 4,
    },
    {
      hz: 5478,
      ms: 750,
      gain: 0.0084,
      at: 95,
      atk: 4,
    },
    {
      hz: 4160,
      ms: 1500,
      gain: 0.0096,
      at: 115,
      atk: 4,
    },
    {
      hz: 4370,
      ms: 1400,
      gain: 0.009,
      at: 115,
      atk: 4,
    },
    {
      hz: 3735,
      ms: 1200,
      gain: 0.0048,
      at: 300,
      atk: 40,
    },
    {
      hz: 3095,
      ms: 1200,
      gain: 0.0042,
      at: 400,
      atk: 40,
    },
  ],
  paid: [
    {
      hz: 587,
      ms: 170,
      gain: 0.05,
      wave: `sine`,
      cut: 2600,
      atk: 5,
    },
    {
      hz: 880,
      ms: 460,
      gain: 0.046,
      wave: `sine`,
      cut: 2800,
      atk: 6,
      at: 95,
    },
    {
      hz: 1760,
      ms: 300,
      gain: 0.009,
      wave: `sine`,
      atk: 8,
      at: 100,
    },
  ],
  landed: [
    {
      hz: 330,
      to: 620,
      ms: 120,
      gain: 0.018,
      wave: `triangle`,
      cut: 1400,
      atk: 30,
    },
    {
      hz: 784,
      ms: 120,
      gain: 0.04,
      wave: `sine`,
      cut: 2600,
      atk: 4,
      at: 70,
    },
    {
      hz: 1047,
      ms: 130,
      gain: 0.04,
      wave: `sine`,
      cut: 2800,
      atk: 4,
      at: 140,
    },
    {
      hz: 1319,
      ms: 520,
      gain: 0.044,
      wave: `sine`,
      cut: 3e3,
      atk: 5,
      at: 210,
    },
    {
      hz: 2638,
      ms: 320,
      gain: 0.007,
      wave: `sine`,
      atk: 8,
      at: 215,
    },
  ],
  plop: [
    {
      hz: 480,
      to: 300,
      glide: 18,
      ms: 23,
      gain: 0.064,
      atk: 1,
    },
    {
      hz: 600,
      to: 900,
      glide: 40,
      ms: 61,
      gain: 0.015,
      atk: 12,
    },
    {
      hz: 960,
      to: 600,
      glide: 18,
      ms: 18,
      gain: 0.016,
      atk: 1,
    },
  ],
  beacon: [
    {
      hz: 2500,
      ms: 5,
      gain: 0.029,
      noise: `lowpass`,
      q: -3,
      atk: 1,
    },
    {
      hz: 880,
      ms: 602,
      gain: 0.026,
      atk: 3,
    },
    {
      hz: 2428.8,
      ms: 283,
      gain: 0.0077,
      atk: 3,
    },
    {
      hz: 4752,
      ms: 172,
      gain: 0.0026,
      atk: 3,
    },
    {
      hz: 882,
      ms: 573,
      gain: 0.014,
      atk: 3,
    },
    {
      hz: 1318.51,
      ms: 562,
      gain: 0.02,
      atk: 3,
    },
    {
      hz: 3639.1,
      ms: 264,
      gain: 0.0059,
      atk: 3,
    },
  ],
  drift: [
    {
      hz: 174,
      to: 155,
      ms: 250,
      gain: 0.034,
      wave: `sine`,
      cut: 640,
      atk: 28,
    },
  ],
  hush: [
    {
      hz: 330,
      to: 247,
      ms: 88,
      gain: 0.03,
      wave: `sine`,
      cut: 720,
      atk: 8,
    },
  ],
  wisp: [
    {
      hz: 660,
      to: 720,
      ms: 38,
      gain: 0.028,
      wave: `sine`,
    },
  ],
  sigh: [
    {
      hz: 262,
      to: 131,
      ms: 28,
      gain: 0.065,
      wave: `triangle`,
      cut: 1700,
      atk: 8,
    },
  ],
  perk: [
    {
      hz: 330,
      ms: 360,
      gain: 0.053,
      wave: `sine`,
      cut: 560,
      atk: 90,
    },
  ],
  purr: [
    {
      hz: 92,
      ms: 350,
      gain: 0.046,
      wave: `triangle`,
      cut: 1100,
      atk: 32,
    },
  ],
  lull: [
    {
      hz: 234,
      ms: 214,
      gain: 0.054,
      wave: `sine`,
      cut: 820,
      atk: 8,
    },
  ],
  whisk: [
    {
      hz: 124,
      to: 65,
      ms: 130,
      gain: 0.067,
      wave: `sine`,
      cut: 560,
      atk: 50,
    },
  ],
  buzz: [
    {
      hz: 344,
      to: 239,
      ms: 24,
      gain: 0.048,
      wave: `triangle`,
      cut: 1100,
      atk: 7,
    },
  ],
  bump: [
    {
      hz: 208,
      to: 165,
      ms: 120,
      gain: 0.03,
      wave: `sine`,
      cut: 520,
      atk: 10,
    },
  ],
  float: [
    {
      hz: 262,
      ms: 322,
      gain: 0.052,
      wave: `sine`,
      cut: 820,
      atk: 16,
    },
  ],
  glide: [
    {
      hz: 397,
      to: 276,
      ms: 205,
      gain: 0.065,
      wave: `sine`,
      cut: 820,
      atk: 90,
    },
  ],
  step: [
    {
      hz: 227,
      to: 114,
      ms: 311,
      gain: 0.051,
      wave: `sine`,
      cut: 820,
      atk: 90,
    },
  ],
  wander: [
    {
      hz: 315,
      ms: 326,
      gain: 0.061,
      wave: `sine`,
      cut: 820,
      atk: 7,
    },
  ],
  tick: [
    {
      hz: 196,
      to: 130,
      ms: 150,
      gain: 0.07,
      wave: `sine`,
      cut: 900,
    },
  ],
  latch: [
    {
      hz: 256,
      ms: 90,
      gain: 0.058,
      wave: `square`,
      cut: 2400,
      atk: 10,
    },
  ],
  hail: [
    {
      hz: 392,
      ms: 360,
      gain: 0.051,
      wave: `sine`,
      cut: 560,
      atk: 90,
    },
  ],
  drape: [
    {
      hz: 220,
      ms: 215,
      gain: 0.059,
      wave: `sine`,
      cut: 560,
      atk: 8,
    },
  ],
  boot: [
    {
      hz: 291,
      ms: 360,
      gain: 0.043,
      wave: `sine`,
      cut: 560,
      atk: 90,
    },
  ],
  drone: [
    {
      hz: 115,
      ms: 294,
      gain: 0.068,
      wave: `sine`,
      cut: 560,
      atk: 72,
    },
  ],
}
const noiseCache = new WeakMap()
function noiseBuffer(e) {
  let t = noiseCache.get(e)
  if (!t) {
    t = e.createBuffer(1, Math.floor(e.sampleRate * 2), e.sampleRate)
    let n = t.getChannelData(0)
    for (let e = 0; e < n.length; e++) n[e] = Math.random() * 2 - 1
    noiseCache.set(e, t)
  }
  return t
}
function playSoundPattern(e, t, n, r = 1, i = 1) {
  for (let a of t) {
    let t = n + (a.at ?? 0) / 1e3
    let o = t + a.ms / 1e3
    let s = a.glide ? t + a.glide / 1e3 : o
    let c
    let l
    if (a.noise) {
      let n = e.createBufferSource()
      n.buffer = noiseBuffer(e)
      n.loop = true
      let r = e.createBiquadFilter()
      r.type = a.noise
      r.frequency.setValueAtTime(a.hz * i, t)
      if (a.to) {
        r.frequency.exponentialRampToValueAtTime(a.to * i, s)
      }
      if (a.q !== void 0) {
        r.Q.value = a.q
      }
      n.connect(r)
      c = n
      l = r
    } else {
      let n = e.createOscillator()
      n.type = a.wave ?? `sine`
      n.frequency.setValueAtTime(a.hz * i, t)
      if (a.to) {
        n.frequency.exponentialRampToValueAtTime(a.to * i, s)
      }
      c = n
      l = n
    }
    let u = e.createGain()
    let d = Math.min((a.atk ?? 4) / 1e3, (a.ms / 1e3) * 0.6)
    let f = (a.gain ?? 0.05) * r
    u.gain.setValueAtTime(1e-4, t)
    if (a.lin) {
      u.gain.linearRampToValueAtTime(f, t + d)
    } else {
      u.gain.exponentialRampToValueAtTime(f, t + d)
    }
    u.gain.exponentialRampToValueAtTime(1e-4, o)
    let p = l
    if (a.cut) {
      let t = e.createBiquadFilter()
      t.type = `lowpass`
      t.frequency.value = a.cut
      l.connect(t)
      p = t
    }
    p.connect(u).connect(e.destination)
    if (a.noise) {
      c.start(t, Math.random() * 1.5)
    } else {
      c.start(t)
    }
    c.stop(o + 0.02)
  }
}
function playPressSound(e, t = 0.25) {
  if (!e || e.state !== `running` || !Number.isFinite(t) || t <= 0) return false
  let n = Math.round(e.sampleRate * 0.03)
  let r = e.createBuffer(1, n, e.sampleRate)
  let i = r.getChannelData(0)
  for (let e = 0; e < n; e += 1) i[e] = (2 * Math.random() - 1) * Math.exp((-5 * e) / n)
  let a = e.createBufferSource()
  a.buffer = r
  let o = e.createBiquadFilter()
  o.type = `bandpass`
  o.frequency.value = 1800
  o.Q.value = 3
  let s = e.createGain()
  let c = e.currentTime
  let l = Math.min(1, t) * 0.4
  s.gain.setValueAtTime(l, c)
  s.gain.exponentialRampToValueAtTime(l * 0.01, c + 0.03)
  a.connect(o)
  o.connect(s)
  s.connect(e.destination)
  a.onended = () => {
    a.disconnect()
    o.disconnect()
    s.disconnect()
  }
  a.start(c)
  return true
}
const silentSource = () => null
const audioDestination = (e) => e.destination
const instruments = {
  wood: {
    partials: [
      [1, 1],
      [2.76, 0.3],
      [5.4, 0.08],
    ],
    damping: 1.3,
  },
  plastic: {
    partials: [
      [1, 1],
      [2.43, 0.4],
      [4.86, 0.14],
    ],
    damping: 0.9,
  },
  glass: {
    partials: [
      [1, 1],
      [2.32, 0.42],
      [4.25, 0.2],
      [6.63, 0.08],
    ],
    damping: 0.55,
  },
  metal: {
    partials: [
      [1, 1],
      [2.76, 0.5],
      [5.4, 0.26],
      [8.93, 0.1],
    ],
    damping: 0.4,
  },
  mallet: {
    partials: [
      [1, 1],
      [3.99, 0.2],
      [9.14, 0.05],
    ],
    damping: 0.8,
  },
  bell: {
    partials: [
      [1, 1],
      [2, 0.34],
      [2.76, 0.2],
      [5.4, 0.07],
    ],
    damping: 0.5,
  },
}
const minimumGain = 1e-4
const roomDelay = 0.015
const strikeCache = new WeakMap()
function strikeBuffer(e) {
  let t = strikeCache.get(e)
  if (!t) {
    t = e.createBuffer(1, e.sampleRate, e.sampleRate)
    let n = t.getChannelData(0)
    for (let e = 0; e < n.length; e++) n[e] = Math.random() * 2 - 1
    strikeCache.set(e, t)
  }
  return t
}
const impulseCache = new WeakMap()
function impulseResponse(e) {
  let t = impulseCache.get(e)
  if (!t) {
    let n = e.sampleRate
    let r = Math.ceil(0.3 * n)
    t = e.createBuffer(2, r, n)
    for (let e = 0; e < 2; e++) {
      let i = t.getChannelData(e)
      let a = 0
      for (let e = Math.floor(0.004 * n); e < r; e++) {
        let t = e / n
        let r = 0.7 * Math.exp(-t / 0.08) + 0.08
        a += r * (Math.random() * 2 - 1 - a)
        i[e] = a * Math.exp(-t / 0.043)
      }
      for (let e = 0; e < 8; e++) {
        let t = Math.floor((0.005 + Math.random() * 0.022) * n)
        i[t] += (Math.random() < 0.5 ? -1 : 1) * (0.5 - e * 0.05)
      }
    }
    impulseCache.set(e, t)
  }
  return t
}
const roomCache = new WeakMap()
function roomEffect(e, t) {
  let n = roomCache.get(t)
  if (!n) {
    n = e.createConvolver()
    n.buffer = impulseResponse(e)
    n.connect(t)
    roomCache.set(t, n)
  }
  return n
}
function scheduleGain(e, t, n, r, i) {
  e.setValueAtTime(0, t)
  e.linearRampToValueAtTime(Math.max(i, minimumGain), t + n)
  e.exponentialRampToValueAtTime(minimumGain, t + n + r)
}
function synthesizeNote(e, t) {
  let { context: n, when: r, pitch: i } = e
  let a = Math.min(12e3, n.sampleRate * 0.45)
  let o = ({
    type: e = `sine`,
    freq: a,
    to: o,
    glide: s,
    bend: c,
    at: l = 0,
    attack: u = 0.002,
    decay: d,
    gain: f,
  }) => {
    let p = r + l
    let m = n.createOscillator()
    let h = n.createGain()
    m.type = e
    let g = a * i
    m.frequency.setValueAtTime(g * (c ?? 1), p)
    if (c !== void 0) {
      m.frequency.exponentialRampToValueAtTime(g, p + roomDelay)
    }
    if (o !== void 0) {
      m.frequency.exponentialRampToValueAtTime(o * i, p + Math.max(s ?? u + d, roomDelay))
    }
    scheduleGain(h.gain, p, u, d, f)
    m.connect(h).connect(t)
    m.start(p)
    m.stop(p + u + d + 0.02)
  }
  let s = ({
    filter: e = `bandpass`,
    freq: a,
    to: o,
    q: s = 1,
    at: c = 0,
    attack: l = 0.002,
    decay: u,
    gain: d,
  }) => {
    let f = r + c
    let p = n.createBufferSource()
    let m = n.createBiquadFilter()
    let h = n.createGain()
    p.buffer = strikeBuffer(n)
    m.type = e
    m.Q.value = s
    m.frequency.setValueAtTime(a * i, f)
    if (o !== void 0) {
      m.frequency.exponentialRampToValueAtTime(o * i, f + l + u)
    }
    scheduleGain(h.gain, f, l, u, d)
    p.connect(m).connect(h).connect(t)
    p.start(f, Math.random() * 0.5)
    p.stop(f + l + u + 0.02)
  }
  return {
    tone: o,
    noise: s,
    click({ freq: e, q: t = 2, at: n = 0, decay: r = 0.005, gain: i }) {
      s({
        freq: e * (0.94 + Math.random() * 0.12),
        q: t,
        at: n,
        attack: 5e-4,
        decay: r,
        gain: i,
      })
    },
    strike({ freq: e, material: t = `plastic`, bend: n = 1.01, at: r = 0, decay: s, gain: c }) {
      let { partials: l, damping: u } = typeof t == `string` ? instruments[t] : t
      for (let [t, d] of l)
        if (!(e * t * i * n > a)) {
          o({
            freq: e * t * (1 + (Math.random() * 2 - 1) * 0.003),
            bend: n,
            at: r,
            attack: 0.001,
            decay: s / t ** u,
            gain: c * d,
          })
        }
    },
  }
}
function makeSound({ name: e, duration: t, vary: n = 0, room: r = 0.12, build: i }) {
  let a = (e) => {
    let { context: t, destination: n } = e
    let a = t.createGain()
    if (((a.gain.value = 0.16 * e.volume), a.connect(n), r > 0)) {
      let e = t.createGain()
      e.gain.value = r * 6
      a.connect(e).connect(roomEffect(t, n))
    }
    i(synthesizeNote(e, a))
  }
  return {
    name: e,
    duration: t,
    render: a,
    play({ volume: e = 1, pitch: t = 1 } = {}) {
      let r = silentSource()
      if (!r || e <= 0) return
      let i = n ? 1 + (Math.random() * 2 - 1) * n : 1
      a({
        context: r,
        destination: audioDestination(r),
        when: r.currentTime + 0.005,
        volume: e,
        pitch: t * i,
      })
    },
  }
}
const selectSound = makeSound({
  name: `Select`,
  duration: 0.05,
  room: 0.08,
  build: (e) => {
    e.click({
      freq: 4500,
      q: 2.5,
      decay: 0.003,
      gain: 0.45,
    })
    e.strike({
      freq: 1700,
      material: `metal`,
      decay: 0.028,
      gain: 0.3,
    })
    e.strike({
      freq: 520,
      material: `wood`,
      bend: 1.15,
      decay: 0.012,
      gain: 0.25,
    })
  },
})
const toggleOnSound = makeSound({
  name: `Toggle on`,
  duration: 0.1,
  room: 0.1,
  build: (e) => {
    e.click({
      freq: 2e3,
      q: 1.5,
      decay: 0.004,
      gain: 0.22,
    })
    e.click({
      freq: 3800,
      q: 2,
      at: 0.024,
      decay: 0.005,
      gain: 0.5,
    })
    e.strike({
      freq: 980,
      material: `plastic`,
      bend: 1.05,
      at: 0.024,
      decay: 0.045,
      gain: 0.5,
    })
    e.strike({
      freq: 190,
      material: `wood`,
      bend: 1.3,
      at: 0.024,
      decay: 0.03,
      gain: 0.35,
    })
  },
})
const toggleOffSound = makeSound({
  name: `Toggle off`,
  duration: 0.1,
  room: 0.1,
  build: (e) => {
    e.click({
      freq: 3800,
      q: 2,
      decay: 0.004,
      gain: 0.22,
    })
    e.click({
      freq: 2e3,
      q: 1.5,
      at: 0.024,
      decay: 0.005,
      gain: 0.5,
    })
    e.strike({
      freq: 640,
      material: `plastic`,
      bend: 1.05,
      at: 0.024,
      decay: 0.045,
      gain: 0.5,
    })
    e.strike({
      freq: 160,
      material: `wood`,
      bend: 1.3,
      at: 0.024,
      decay: 0.03,
      gain: 0.35,
    })
  },
})
const switchSound = makeSound({
  name: `Switch`,
  duration: 0.07,
  vary: 0.03,
  room: 0.1,
  build: (e) => {
    e.click({
      freq: 2600,
      q: 1.5,
      decay: 0.004,
      gain: 0.45,
    })
    e.strike({
      freq: 720,
      material: `plastic`,
      decay: 0.02,
      gain: 0.35,
    })
    e.click({
      freq: 3800,
      q: 1.8,
      at: 0.022,
      decay: 0.004,
      gain: 0.5,
    })
    e.strike({
      freq: 1400,
      material: `plastic`,
      at: 0.022,
      decay: 0.03,
      gain: 0.4,
    })
  },
})
const checkSound = makeSound({
  name: `Check`,
  duration: 0.12,
  vary: 0.03,
  room: 0.1,
  build: (e) => {
    e.click({
      freq: 3200,
      q: 1.6,
      decay: 0.004,
      gain: 0.45,
    })
    e.strike({
      freq: 520,
      material: `wood`,
      decay: 0.04,
      gain: 0.5,
    })
    e.click({
      freq: 4800,
      q: 1.8,
      at: 0.04,
      decay: 0.003,
      gain: 0.4,
    })
    e.strike({
      freq: 980,
      material: `mallet`,
      at: 0.04,
      decay: 0.06,
      gain: 0.55,
    })
  },
})
export {
  toggleOffSound,
  selectSound,
  playPressSound,
  makeSound,
  soundPatterns,
  checkSound,
  switchSound,
  playSoundPattern,
  toggleOnSound,
}
