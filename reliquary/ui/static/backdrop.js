/* The open vault's own background: a picture or a video of the user's in place
   of the theme's ink. It lies in the vault like any file; the lock screen, which
   is one for all the vaults, has the ink */

// im: the picture (of a video, a frame), once it is here. seen, at: how much of
// it is seen and which part, in % (seen 0: by itself, see fairShare). plates:
// whether the words on it have the panels' colour behind them
const backdrop = { blob: "", im: null, video: "", frame: 0, seen: 0, at: 50, plates: false, trying: false };

async function pictureOf(blob) {
  const im = new Image(); im.src = "/thumb/" + blob;
  try { await im.decode(); return im; } catch (e) { return null; }  // lost or damaged: the ink stays
}
// as the settings say. (None there at all: the page is newer than the program at work)
async function showBackdrop() {
  const blob = settings.backdrop || "";
  backdrop.seen = settings.backdrop_seen; backdrop.at = settings.backdrop_at; backdrop.plates = !!settings.backdrop_plates;
  if (blob !== backdrop.blob) {
    backdrop.blob = blob;
    if (blob) document.body.classList.add("own-bg");  // till it is here: the last one, or no ink either
    const im = blob && await pictureOf(blob);
    if (blob !== backdrop.blob) return;  // locked meanwhile, or another one is chosen
    backdrop.im = im || null;
  }
  drawBackdrop();
}
function drawBackdrop() {
  const { im, at } = backdrop, seen = im ? backdrop.seen || fairShare(im) : 0;
  document.body.style.cssText = im ? `--own: url(${im.src}); --seen: ${seen}%; --at: ${at}%` : "";
  document.body.classList.toggle("own-bg", !!im); document.body.classList.toggle("plates", !!im && backdrop.plates);
  slide($("#bdSeen"), seen); $("#bdPlates").checked = backdrop.plates; $("#bdPic").tabIndex = im ? 0 : -1; $("#bdPic").ariaValueNow = at;
  for (const id of ["#bdOff", "#bdHow"]) $(id).classList.toggle("hidden", !im);
  playBackdrop();
}
/* The video, if it is one: as things are now. Over its still frame, and without
   sound. It stands while nobody looks: another window is in front, or the viewer
   is open */
function playBackdrop() {
  const v = $("#bdVideo"), blob = backdrop.im && settings.backdrop_video || "";
  if (blob !== backdrop.video) {
    backdrop.video = blob; v.cancelVideoFrameCallback(backdrop.frame);
    document.body.classList.remove("own-video"); $$(".under canvas").forEach(c => { c.width = 0; });
    if (blob) { v.src = "/blob/" + blob; nextFrame(); } else { v.removeAttribute("src"); v.load(); }
  }
  if (blob && document.hasFocus() && $("#lb").classList.contains("hidden")) v.play().catch(() => {}); else v.pause();
}
function nextFrame() {
  backdrop.frame = $("#bdVideo").requestVideoFrameCallback(() => { document.body.classList.add("own-video"); underVideo(); nextFrame(); });
}
// what is on it now, once more under the buttons that the tiles go under (.under)
function underVideo() {
  const v = $("#bdVideo"), size = { width: v.videoWidth, height: v.videoHeight };
  $$(".stuck .under canvas").forEach(c => { if (c.width !== size.width || c.height !== size.height) Object.assign(c, size); c.getContext("2d").drawImage(v, 0, 0); });
}
for (const type of ["focus", "blur"]) addEventListener(type, playBackdrop);
function dropBackdrop() { Object.assign(backdrop, { blob: "", im: null }); tryOn(false); drawBackdrop(); }
/* How much of it is seen to begin with: under a dark theme a bright picture
   would outshine the tiles, so it may change the theme's own colour by 90 of
   255. What is farthest from that colour decides: the brightest places, under a
   light theme the darkest (but for 28 of the 576 points) */
function fairShare(im) {
  const g = new OffscreenCanvas(24, 24).getContext("2d"), grey = (r, g, b) => .3 * r + .59 * g + .11 * b, all = [];
  g.drawImage(im, 0, 0, 24, 24);
  const px = g.getImageData(0, 0, 24, 24).data, theme = grey(...rgbOf(getComputedStyle(document.body).backgroundColor));
  for (let i = 0; i < px.length; i += 4) all.push(grey(px[i], px[i + 1], px[i + 2]));
  const far = all.sort((a, b) => a - b)[theme < 128 ? 547 : 28];
  return Math.round(Math.min(85, 9000 / Math.abs(far - theme)));
}

/* ---------- choosing it ---------- */
const setBackdrop = from => keep(from, "/api/backdrop").then(showBackdrop).catch(oops);
$("#bdOff").onclick = () => setBackdrop({});
// in the gallery: a click on a file makes it the background at once, one after another till «Готово»
function tryOn(on) { backdrop.trying = on; $("#tryBar").classList.toggle("hidden", !on); }
$("#bdGallery").onclick = () => { setSelecting(false); if (aside()) chooseColl(backTo()); openView("gallery"); tryOn(true); };
$("#tryDone").onclick = () => { openView("settings"); $("#bdCard").scrollIntoView({ block: "center" }); };
addEventListener("keydown", e => { if (backdrop.trying && e.key === "Escape" && forPage(e)) $("#tryDone").click(); });

$("#bdSeen").oninput = () => { backdrop.seen = +$("#bdSeen").value; drawBackdrop(); };
$("#bdSeen").onchange = () => keep({ backdrop_seen: backdrop.seen }).catch(oops);
$("#bdPlates").onchange = () => { backdrop.plates = $("#bdPlates").checked; drawBackdrop(); keep({ backdrop_plates: backdrop.plates }).catch(oops); };
/* Which part: the picture covers the window, so on two sides some of it is out
   of sight. In the little window (#bdPic) it is moved by the mouse or the arrows */
function movePart(at) { backdrop.at = Math.min(100, Math.max(0, at)); drawBackdrop(); }
const savePart = () => keep({ backdrop_at: backdrop.at }).catch(oops);
$("#bdPic").onpointerdown = e => {
  const box = e.currentTarget, { im, at } = backdrop; if (!im) return;
  const k = Math.max(box.clientWidth / im.naturalWidth, box.clientHeight / im.naturalHeight);
  const wide = im.naturalWidth * k - box.clientWidth, tall = im.naturalHeight * k - box.clientHeight, out = Math.max(wide, tall);
  const along = m => wide > tall ? m.clientX : m.clientY, from = along(e);
  if (out < 1) return;
  box.setPointerCapture(e.pointerId);
  box.onpointermove = m => movePart(at - (along(m) - from) / out * 100);
  box.onlostpointercapture = () => { box.onpointermove = box.onlostpointercapture = null; savePart(); };
};
$("#bdPic").onkeydown = e => {
  const step = { ArrowUp: -5, ArrowLeft: -5, ArrowDown: 5, ArrowRight: 5 }[e.key];
  if (step && backdrop.im) { e.preventDefault(); movePart(backdrop.at + step); savePart(); }
};
