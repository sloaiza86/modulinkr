import { soundEnabled, storeSound } from '../sound'
import {
  toggleOffSound,
  selectSound,
  playPressSound,
  makeSound,
  soundPatterns,
  checkSound,
  switchSound,
  playSoundPattern,
  toggleOnSound,
} from './sounds.js'
let audioContext = null
let cuesEnabled = soundEnabled()
const soundEffects = {
  tap: selectSound,
  on: toggleOnSound,
  off: toggleOffSound,
  theme: switchSound,
  success: checkSound,
  notify: makeSound({
    name: 'Notify',
    duration: 0.55,
    room: 0.3,
    build: (v) => {
      v.click({
        freq: 5000,
        q: 1.5,
        decay: 0.003,
        gain: 0.16,
      })
      v.strike({
        freq: 1568,
        material: 'bell',
        bend: 1.004,
        decay: 0.48,
        gain: 0.42,
      })
      v.tone({
        freq: 1573,
        decay: 0.45,
        gain: 0.2,
      })
    },
  }),
}
function requestAudioContext() {
  if (cuesEnabled)
    try {
      if (!audioContext || audioContext.state === `closed`) {
        audioContext = new (window.AudioContext || window.webkitAudioContext)()
      }
      if (audioContext.state !== `running`) {
        audioContext.resume().catch(() => {})
      }
      return audioContext
    } catch {
      return null
    }
}
function playCue(e) {
  let t = requestAudioContext()
  if (!t) return
  let n = () => {
    if (cuesEnabled && audioContext === t) {
      if (e === `lirki`) return playSoundPattern(t, soundPatterns.glint, t.currentTime + 0.005, 0.88)
      if (e === `press`) return playPressSound(t, 0.54)
      soundEffects[e]?.render({
        context: t,
        destination: t.destination,
        volume: e === `tap` ? 0.68 : 0.88,
        when: t.currentTime + 0.006,
        pitch: 1,
      })
    }
  }
  if (t.state === `running`) {
    n()
  } else {
    t.resume()
      .then(n)
      .catch(() => {})
  }
}
export function setAudioEnabled(enabled) {
  cuesEnabled = enabled
  storeSound(enabled)
  if (!enabled) {
    const context = audioContext
    audioContext = null
    context?.close().catch(() => {})
  }
}
export { requestAudioContext, playCue }
