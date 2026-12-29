// The settings page's meter Background slider. A step shows at once; it is saved
// (set_gauge_opacity) once the slider rests for OPACITY_SAVE_MS, or at once on
// release, blur or page hide, so a held key or slow drag writes prefs.json once. After a save the slider
// keeps what was asked; only a refused save puts it back, as the theme picker does.
// Tauri does not order a channel push before a command's reply, so the app's
// pushes (opacity_subscribe) are held while a value is unsaved or a save is in
// flight; only a refused save puts the slider back, saying why in the row's note.
import { snap } from "../opacity.js";

export const OPACITY_SAVE_MS = 250;

/**
 * `input`: the range; `value`: its visible "80%"; `invoke(command, args)`;
 * `subscribe(onValue)`: the saved opacity, now and after each change;
 * `note(text)`: the row's status line ("" clears it); `shown(v)`: hears each value shown; `log`: where a refused
 * save is reported; `win`: for pagehide. Returns `pick(v)`, which shows and
 * saves a value at once, as a release does.
 */
export function wireOpacityPick({ input, value, invoke, subscribe, note, shown = () => {}, log, win = globalThis, wait = OPACITY_SAVE_MS }) {
  let heard = null; // the saved value, as the app last pushed it
  let asked = null; // shown on the slider, not saved yet
  let pending = 0; // saves not yet answered
  let timer = 0;
  let kept = Promise.resolve(true); // whether the last save was taken

  const show = (v) => {
    input.value = String(v);
    input.setAttribute("aria-valuetext", `${v}%`);
    value.textContent = `${v}%`;
    shown(v);
  };
  const settled = () => asked === null && pending === 0;

  subscribe((v) => {
    heard = v;
    if (settled()) show(v);
  });

  function save() {
    clearTimeout(timer);
    timer = 0;
    if (asked === null) return kept;
    const v = asked;
    asked = null;
    pending += 1;
    kept = invoke("set_gauge_opacity", { opacity: v }).then(
      () => {
        pending -= 1;
        note("");
        if (settled()) show(v);
        return true;
      },
      (err) => {
        pending -= 1;
        log.error(`set_gauge_opacity refused ${v}%, so the gauge keeps the saved value`, err);
        note(`Not saved: ${err}`);
        if (settled() && heard !== null) show(heard);
        return false;
      },
    );
    return kept;
  }

  const ask = (v) => {
    show(v);
    if (v === asked) return; // the thumb moved within one step
    asked = v;
    clearTimeout(timer);
    timer = setTimeout(save, wait);
  };
  input.addEventListener("input", () => ask(snap(Number(input.value))));
  input.addEventListener("pointerup", save);
  input.addEventListener("blur", save);
  win.addEventListener?.("pagehide", save);
  return (v) => {
    ask(snap(v));
    return save();
  };
}
