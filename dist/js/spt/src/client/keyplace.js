/** A track made by "Set key" at time 0 has nothing to animate to yet: two equal keys this far apart, which holds the value. */
export const HOLD = 0.05;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const close = (a, b) => Math.abs(a - b) <= 0.00005;
const digits = (a) => Number(a.toFixed(9));
/** A track that only holds a value: it was started with a key and has not been given a second one. */
export const holding = (t) => {
    const k = t.keyframes ?? [];
    return k.length === 2 && (t.duration ?? 1) <= HOLD + 1e-9 && same(k[0].value, k[1].value);
};
/** A new track for the first key set on a property: where it was at the start, then the value at `time`. At time 0 it just holds. */
export function begin(base, value, time, make) {
    if (time > 0)
        return { delay: 0, duration: digits(time), keyframes: [make(base, 0), make(value, 1)] };
    return { delay: 0, duration: HOLD, keyframes: [make(value, 0), make(value, 1)] };
}
/** Put `next` on the track at `time` (seconds on the slide). `start` is where the track begins now, which is not its delay when
 *  the track is triggered by something else. Changes the track in place and returns what happened. */
export function place(t, time, next, start) {
    const frames = t.keyframes ?? [];
    const span = t.duration ?? 1;
    const times = frames.map((f) => start + f.offset * span);
    const hit = times.findIndex((x) => close(x, time));
    if (hit >= 0) {
        frames[hit] = { ...next, offset: frames[hit].offset };
        return "replaced";
    }
    const first = times[0], last = times.at(-1);
    if (time > first && time < last) {
        frames.push({ ...next, offset: digits((time - start) / span) });
        frames.sort((a, b) => a.offset - b.offset);
        return "inserted";
    }
    // outside the track: keep every key where it is in time and let the track grow to reach the new one
    let kept = frames.map((f, i) => ({ f, at: times[i] }));
    if (holding(t))
        kept = [kept[0]]; // the second key was only there to hold the value
    const entries = [...kept, { f: { ...next }, at: time }].sort((a, b) => a.at - b.at);
    const from = entries[0].at, to = entries.at(-1).at;
    t.delay = digits((t.delay ?? 0) + (from - start));
    t.duration = digits(to - from);
    t.keyframes = entries.map(({ f, at }, i) => ({ ...f, offset: i === 0 ? 0 : i === entries.length - 1 ? 1 : digits((at - from) / (to - from)) }));
    return time > last ? "extended-end" : "extended-start";
}
