// The meter's own clock: it reads the account files and redraws its
// countdown only while the meter shows (the app's Show the meter).

/**
 * `read` runs at once and every `readMs`, `draw` every `drawMs`, while shown.
 * `set(on)` follows the app; `shown` says how it stands, for a read that
 * lands after the meter was hidden. Starts at rest.
 */
export function createSampler({ read, readMs, draw, drawMs, every = setInterval, stop = clearInterval }) {
  let timers = [];
  let shown = false;
  return {
    get shown() {
      return shown;
    },
    set(on) {
      if (on === shown) return;
      shown = on;
      for (const t of timers) stop(t);
      timers = [];
      if (!on) return;
      timers = [every(read, readMs), every(draw, drawMs)];
      read();
    },
  };
}
