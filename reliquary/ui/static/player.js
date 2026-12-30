/* The viewer's own player of videos, and the whole screen */

// the viewer's player opens with the sound and speed as they were last
// left (saved in the vault's settings a moment after the slider stops); a
// long video also where it was left
let soundTimer = null, placeTimer = null;
const RATES = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
const LONG_VIDEO = 120;  // seconds
const lbVideo = () => $("#lbStage video.play");
const rateText = r => (I18N.lang === "en" ? String(r) : String(r).replace(".", ",")) + "×";
const playToggle = v => { if (v.paused) v.play().catch(() => {}); else v.pause(); };
/* The whole screen: the viewer already fills the page, so it only drops its
   side panel, and the app makes the window itself cover the screen
   (JsApi.fullscreen). In a plain browser: the browser's own full screen */
let fullBusy = false;
const isFull = () => $("#lb").classList.contains("full");
const frames = n => new Promise(r => { const f = () => n-- > 0 ? requestAnimationFrame(f) : r(); f(); });
async function fullWindow(on) {
  const app = window.pywebview && window.pywebview.api && window.pywebview.api.fullscreen;
  if (app && await app(on)) return;
  if (on) await document.documentElement.requestFullscreen(); else if (document.fullscreenElement) await document.exitFullscreen();
}
// until the window has its new size and the page has caught up with it
async function settled() {
  let w = 0, h = 0, same = 0;
  for (const from = performance.now(); same < 4 && performance.now() - from < 600;) {
    await frames(1);
    same = w === innerWidth && h === innerHeight ? same + 1 : 0; w = innerWidth; h = innerHeight;
  }
}
async function fullSet(on) {
  const lb = $("#lb");
  if (fullBusy || on === isFull() || lb.classList.contains("hidden")) return;
  fullBusy = true;
  try {
    lb.classList.add("moving");
    await sleep(75); await frames(2);  // dark first
    lb.classList.toggle("full", on);
    await fullWindow(on);
    await settled();
  } catch (e) { lb.classList.toggle("full", !on); }
  finally {
    fullBusy = false;
    lb.classList.remove("moving");
    if (lb.classList.contains("hidden")) fullOff();  // closed or locked meanwhile
    const b = $(".vbar [data-p=full]"); if (b) b.innerHTML = isFull() ? PLAYER_ICON.small : PLAYER_ICON.full;
    playerAwake();
  }
}
function fullOff() { $("#lb").classList.remove("full"); fullWindow(false).catch(() => {}); }
const fullToggle = () => fullSet(!isFull());
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && isFull() && !fullBusy) fullSet(false); });
const PLAYER_ICON = {
  play: svg(`<path d="M7 4.5v15l12-7.5z" fill="currentColor"/>`),
  pause: svg(`<path d="M8 5v14M16 5v14" stroke-width="3.4"/>`),
  sound: svg(`<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path d="M15.5 9a4.2 4.2 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11"/>`),
  mute: svg(`<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/>`),
  full: svg(`<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>`),
  small: svg(`<path d="M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5"/>`),
};
let idleTimer = null;
function playerAwake() {
  const st = $("#lbStage"), v = lbVideo();
  st.classList.remove("vidle"); clearTimeout(idleTimer);
  if (v && !v.paused) idleTimer = setTimeout(() => {
    const bar = $(".vbar");
    // not while the bar is in use: the mouse on it, its list of speeds open
    if (bar && (bar.matches(":hover") || bar.contains(document.activeElement))) return playerAwake();
    if (lbVideo() && !lbVideo().paused) st.classList.add("vidle");
  }, 2400);
}
$("#lb .stage").addEventListener("pointermove", playerAwake);
function playerBar(v) {
  const bar = document.createElement("div"), st = $("#lbStage");
  bar.className = "vbar";
  bar.innerHTML = `<button data-p="play" title="Пауза / дальше (пробел)"></button><span class="vt now" data-raw>0:00</span>
    <div class="vline"><input type="range" class="vseek" min="0" max="1" step="any" value="0" aria-label="Перемотка"><span class="vat" data-raw></span></div>
    <span class="vt all" data-raw></span>
    <button data-p="mute" title="Звук вкл. / выкл. (M)"></button><input type="range" class="vvol" min="0" max="1" step="0.01" aria-label="Громкость" title="Громкость">
    <select class="vrate" title="Скорость">${RATES.map(r => `<option value="${r}">${rateText(r)}</option>`).join("")}</select>
    <button data-p="full" title="Во весь экран (двойной клик по видео)">${isFull() ? PLAYER_ICON.small : PLAYER_ICON.full}</button>`;
  const q = x => bar.querySelector(x), seek = q(".vseek"), vol = q(".vvol"), rate = q(".vrate"), at = q(".vat");
  const len = () => Number.isFinite(v.duration) ? v.duration : v.seekable.length ? v.seekable.end(v.seekable.length - 1) : 0;
  let drag = false;
  const paint = () => {
    const d = len(), now = drag ? +seek.value : v.currentTime;
    seek.max = d || 1; if (!drag) seek.value = now;
    let b = 0; for (let i = 0; i < v.buffered.length; i++) if (v.buffered.start(i) <= v.currentTime + .5) b = Math.max(b, v.buffered.end(i));
    seek.style.setProperty("--p", (d ? now / d * 100 : 0) + "%"); seek.style.setProperty("--b", (d ? b / d * 100 : 0) + "%");
    const text = clock(now); if (q(".now").textContent !== text) q(".now").textContent = text;
    const all = d ? clock(d) : ""; if (q(".all").textContent !== all) q(".all").textContent = all;
  };
  const run = () => { if (!v.isConnected) return; paint(); if (!v.paused) requestAnimationFrame(run); };
  const buttons = () => {
    q("[data-p=play]").innerHTML = v.paused ? PLAYER_ICON.play : PLAYER_ICON.pause;
    const off = v.muted || !v.volume;
    q("[data-p=mute]").innerHTML = off ? PLAYER_ICON.mute : PLAYER_ICON.sound;
    slide(vol, off ? 0 : v.volume);
    if (![...rate.options].some(o => +o.value === v.playbackRate)) rate.add(new Option(rateText(v.playbackRate), v.playbackRate));
    rate.value = String(v.playbackRate);
  };
  v.addEventListener("play", () => { buttons(); run(); playerAwake(); });
  v.addEventListener("pause", () => { buttons(); paint(); playerAwake(); });
  for (const ev of ["volumechange", "ratechange"]) v.addEventListener(ev, () => { buttons(); playerAwake(); });
  for (const ev of ["loadedmetadata", "durationchange", "progress", "seeked", "timeupdate"]) v.addEventListener(ev, paint);
  for (const ev of ["waiting", "seeking"]) v.addEventListener(ev, () => { clearTimeout(v._wait); v._wait = setTimeout(() => st.classList.toggle("vwait", v.isConnected && v.readyState < 3), 250); });
  for (const ev of ["playing", "canplay", "seeked", "pause", "error"]) v.addEventListener(ev, () => { clearTimeout(v._wait); st.classList.remove("vwait"); });
  v.addEventListener("durationchange", drawTicks);
  v.addEventListener("error", () => { if (v.isConnected && v.getAttribute("src")) toast("Это видео не открывается", true); });
  // a double click is the whole screen: its first click must not pause
  let click = null;
  v.addEventListener("click", e => {
    clearTimeout(click);
    if (e.detail < 2) click = setTimeout(() => { if (v.isConnected) playToggle(v); }, 230);
  });
  v.addEventListener("dblclick", fullToggle);
  q("[data-p=play]").onclick = () => playToggle(v);
  q("[data-p=mute]").onclick = () => { if (!v.volume) v.volume = .5; else v.muted = !v.muted; };
  q("[data-p=full]").onclick = fullToggle;
  // dragging: the picture follows, one jump at a time
  seek.oninput = () => { drag = true; paint(); if (!v.seeking) v.currentTime = +seek.value; };
  seek.onchange = () => { drag = false; v.currentTime = +seek.value; seek.blur(); };
  vol.oninput = () => { v.volume = +vol.value; v.muted = !+vol.value; };
  vol.onchange = () => vol.blur();
  rate.onchange = () => { v.playbackRate = +rate.value; rate.blur(); };
  // a click leaves the focus on the button, and the space bar would press it
  bar.addEventListener("click", e => { const b = e.target.closest("button"); if (b && e.detail) b.blur(); });
  q(".vline").addEventListener("pointermove", e => {
    const r = seek.getBoundingClientRect(), wide = r.width - 14, x = Math.min(1, Math.max(0, (e.clientX - r.left - 7) / wide));
    const m = markNear(x * len(), 8 / wide * len());
    at.textContent = m ? `${clock(m.t)} · ${m.text}` : clock(x * len());
    const half = at.offsetWidth / 2;  // long words stay over the line
    at.style.left = Math.max(half, Math.min(r.width - half, 7 + x * wide)) + "px";
  });
  st.appendChild(bar); buttons(); paint(); playerAwake();
}
function wirePlayer(v, it) {
  v.volume = Math.min(1, Math.max(0, settings.video_volume ?? 1));
  v.muted = !!settings.video_muted;
  v.playbackRate = v.defaultPlaybackRate = settings.video_rate || 1;
  v.addEventListener("ratechange", () => {
    const r = v.playbackRate;
    if (r === (settings.video_rate || 1) || r < 0.25 || r > 2) return;
    settings.video_rate = r;
    api("/api/settings", { video_rate: r }).catch(() => {});
  });
  v.addEventListener("loadedmetadata", () => {
    const at = (settings.video_pos || {})[it.key];
    if (v.duration >= LONG_VIDEO && at > 5 && at < v.duration - 10) {
      v.currentTime = at;
      toast(`Продолжаю с ${clock(at)}`);
    }
  }, { once: true });
  v.addEventListener("pause", () => rememberPlace(v));
  v.addEventListener("ended", () => rememberPlace(v, true));
  v.addEventListener("timeupdate", () => {
    if (!placeTimer) placeTimer = setTimeout(() => { placeTimer = null; rememberPlace(v); }, 30000);
  });
  v.addEventListener("volumechange", () => {
    const vol = Math.round(v.volume * 1000) / 1000, muted = v.muted;
    if (vol === settings.video_volume && muted === settings.video_muted) return;
    settings.video_volume = vol; settings.video_muted = muted;
    clearTimeout(soundTimer);
    soundTimer = setTimeout(() => api("/api/settings", { video_volume: vol, video_muted: muted })
      .catch(() => {}), 600);
  });
  playerBar(v);
}
// near the start or the end it counts as not begun / watched: forgotten
function rememberPlace(v, done) {
  if (!v || !v._it || !(v.duration >= LONG_VIDEO)) return;
  const at = v.currentTime, pos = done || at < 5 || at > v.duration - 10 ? 0 : Math.floor(at);
  const { key } = v._it, map = settings.video_pos || (settings.video_pos = {});
  if ((map[key] || 0) === pos) return;
  if (pos) map[key] = pos; else delete map[key];
  api("/api/video_pos", { key, pos }).catch(() => {});
}
