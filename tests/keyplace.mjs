// Where a new key goes on a track (src/client/keyplace.ts), run against the compiled client.
import assert from "node:assert/strict";
import { begin, place, holding, HOLD } from "../dist/js/spt/src/client/keyplace.js";

const key = (value, offset = 0) => ({ offset, value });
const times = (t) => t.keyframes.map((k) => +(t.delay + k.offset * t.duration).toFixed(6));
const values = (t) => t.keyframes.map((k) => k.value);
const track = (spec) => ({ id: "t", target_id: "o", property: "x", effect: "keyframe", ...spec });
const make = (v, o) => key(v, o);

// A first key at time 0 only holds; a first key later starts from where the object was.
{
  const b = begin(100, 100, 0, make);
  assert.deepEqual([b.delay, b.duration, b.keyframes.map((k) => k.value)], [0, HOLD, [100, 100]]);
  const t = track(begin(100, 400, 2, make));
  assert.deepEqual([times(t), values(t)], [[0, 2], [100, 400]]);
}
// The second key after a held first key ends the track there, and the track holds its value afterwards.
{
  const t = track(begin(100, 100, 0, make));
  assert.ok(holding(t));
  assert.equal(place(t, 2, key(400), 0), "extended-end");
  assert.deepEqual([times(t), values(t), t.duration, t.delay], [[0, 2], [100, 400], 2, 0]);
  assert.ok(!holding(t));
}
// A held track keyed earlier than where it starts.
{
  const t = track({ delay: 3, ...{ duration: HOLD, keyframes: [key(7), key(7, 1)] } });
  assert.equal(place(t, 1, key(9), 3), "extended-start");
  assert.deepEqual([times(t), values(t), t.delay], [[1, 3], [9, 7], 1]);
}
// Keys beyond the end of a real track extend it and leave every other key where it was in time.
{
  const t = track({ delay: 0, duration: 2, keyframes: [key(0, 0), key(50, 0.5), key(100, 1)] });
  assert.equal(place(t, 5, key(300), 0), "extended-end");
  assert.deepEqual([times(t), values(t)], [[0, 1, 2, 5], [0, 50, 100, 300]]);
  assert.deepEqual([t.keyframes[0].offset, t.keyframes.at(-1).offset], [0, 1]);
}
// Before the start: the delay moves and the other keys stay put in time, including with a delay and a trigger offset.
{
  const t = track({ delay: 2, duration: 2, keyframes: [key(0, 0), key(100, 1)] });
  assert.equal(place(t, 1, key(-5), 2), "extended-start");
  assert.deepEqual([times(t), values(t), t.delay], [[1, 2, 4], [-5, 0, 100], 1]);
  const triggered = track({ delay: 0, duration: 2, keyframes: [key(0, 0), key(100, 1)] });   // really starts at 10 s (after something else)
  assert.equal(place(triggered, 13, key(200), 10), "extended-end");
  assert.deepEqual([triggered.delay, triggered.duration], [0, 3]);                          // still 10 s after its trigger
}
// Inside the track a key is inserted, and at the time of an existing key it replaces that key's value and keeps its place.
{
  const t = track({ delay: 0, duration: 4, keyframes: [key(0, 0), key(100, 1)] });
  assert.equal(place(t, 1, key(30), 0), "inserted");
  assert.deepEqual([times(t), values(t)], [[0, 1, 4], [0, 30, 100]]);
  assert.equal(place(t, 1.00001, key(31), 0), "replaced");
  assert.deepEqual(values(t), [0, 31, 100]);
  assert.equal(place(t, 4, key(120), 0), "replaced");
  assert.deepEqual(values(t), [0, 31, 120]);
}
// Structured values (a colour, an outline) are compared whole; keys keep their ids and easing.
{
  const outline = { vertices: [{ x: 0, y: 0 }] };
  const t = track({ property: "geometry", delay: 0, duration: HOLD, keyframes: [key(outline), key({ ...outline }, 1)] });
  assert.ok(holding(t));
  const kept = { id: "k1", offset: 0, value: "a", easing: "step" };
  const u = track({ delay: 0, duration: 1, keyframes: [kept, { offset: 1, value: "b" }] });
  place(u, 2, key("c"), 0);
  assert.deepEqual([u.keyframes[0].id, u.keyframes[0].easing], ["k1", "step"]);
}
// Offsets are always strictly increasing and span 0..1.
for (let seed = 1; seed <= 200; seed++) {
  let s = seed;
  const rnd = () => (s = (s * 1103515245 + 12345) % 2147483648) / 2147483648;
  const t = track(begin(0, 0, 0, make));
  const at = new Map([[0, 0]]);
  for (let i = 0; i < 12; i++) {
    const time = Math.round(rnd() * 100) / 10, value = Math.round(rnd() * 1000);
    place(t, time, key(value), t.delay);
    at.set(time, value);
    const offs = t.keyframes.map((k) => k.offset);
    assert.equal(offs[0], 0); assert.equal(offs.at(-1), 1);
    assert.ok(offs.every((o, j) => j === 0 || o > offs[j - 1]), `seed ${seed}: ${offs}`);
    for (const [when, v] of at) {                                                           // every key set is still where it was set
      const j = times(t).findIndex((x) => Math.abs(x - when) < 1e-4);
      if (j >= 0 && !(holding(t))) assert.equal(t.keyframes[j].value, v, `seed ${seed} time ${when}`);
    }
  }
}
console.log("keyplace ok");
