import assert from "node:assert/strict";
import test from "node:test";
import { render, server } from "../server.js";
import { validate } from "../spec.js";
import { layout } from "../layout.js";

const base = { schema_version: 1, request_id: "fixture", title: "Assessment hypothesis",
  formats: ["png", "excalidraw"], type: "flowchart",
  nodes: [{ id: "one", label: "Recorded observation" }, { id: "two", label: "Prior practice" }],
  edges: [{ from: "one", to: "two", label: "Suggests", status: "hypothesis" }] };

test("version, bounds, references and text are validated", () => {
  for (const change of [
    { schema_version: 2 }, { nodes: [base.nodes[0], base.nodes[0]] },
    { edges: [{ from: "one", to: "missing" }] }, { title: "<iframe>" },
    { nodes: Array.from({ length: 18 }, (_, i) => ({ id: "n" + i, label: "Item" })) },
  ]) assert.throws(() => validate({ ...base, ...change }));
  assert.equal(layout(validate(base)).find((e) => e.id === "edge_0").strokeStyle, "dashed");
});

test("strict editable import rejects active content", () => {
  const raw = { ...base, nodes: undefined, edges: undefined, type: "editable",
    scene: { type: "excalidraw", version: 2, files: {}, elements: [
      { id: "one", type: "rectangle", x: 5, y: 6, width: 80, height: 60,
        strokeColor: "#1e1e1e", backgroundColor: "transparent", link: "https://example.test" },
    ] } };
  assert.throws(() => validate(raw));
  delete raw.scene.elements[0].link;
  assert.equal(validate({ ...raw, operations: [{ id: "one", dx: 10 }] }).elements[0].x, 15);
});

test("HTTP validation returns machine-readable errors", async () => {
  const app = server();
  await new Promise((resolve) => app.listen(0, "127.0.0.1", resolve));
  try {
    const response = await fetch("http://127.0.0.1:" + app.address().port + "/render", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...base, version: 2 }),
    });
    assert.equal(response.status, 422);
    assert.equal((await response.json()).error.code, "invalid_specification");
  } finally {
    await new Promise((resolve) => app.close(resolve));
  }
});

test("disabled renderer reports its state and rejects render jobs", async () => {
  const app = server({ enabled: false });
  await new Promise((resolve) => app.listen(0, "127.0.0.1", resolve));
  try {
    const url = "http://127.0.0.1:" + app.address().port;
    assert.equal((await (await fetch(url + "/health")).json()).enabled, false);
    const rejected = await fetch(url + "/render", { method: "POST" });
    assert.equal(rejected.status, 503);
    assert.equal((await rejected.json()).error.code, "renderer_disabled");
  } finally {
    await new Promise((resolve) => app.close(resolve));
  }
});

test("sketch limits are independent of diagram bounds", () => {
  const { nodes, edges, ...simple } = base;
  const shape = { id: "circle", shape: "ellipse", x: 0.2, y: 0.3, width: 0.2, height: 0.2 };
  const sketch = { ...simple, type: "sketch", primitives: [shape] };
  assert.equal(layout(validate(sketch))[0].height, layout(validate(sketch))[0].width);
  assert.doesNotThrow(() => validate({ ...sketch, primitives: Array.from({ length: 64 },
    (_, i) => ({ ...shape, id: "circle" + i })) }));
  for (const invalid of [
    { fill: "url(https://example.invalid)" }, { angle: 4 }, { opacity: 200 }, { rounded: true },
    { points: [[0, 0], [0.1, 0.2]] },
  ]) assert.throws(() => validate({ ...sketch, primitives: [{ ...shape, ...invalid }] }));
  const points = Array.from({ length: 96 }, (_, i) => [i / 100, 0.2]);
  const oversized = Array.from({ length: 17 }, (_, i) => ({ id: "path" + i, shape: "line", x: 0, y: 0.2, points }));
  assert.throws(() => validate({ ...sketch, primitives: oversized }), { code: "resource_limit" });
});

const browser = { skip: !process.env.CHROMIUM_PATH };
test("official exports render graphs, quantitative charts and sketches locally", browser, async () => {
  const fixture = { ...base, formats: ["png", "excalidraw", "svg"] };
  const first = await render(fixture);
  assert.ok(first.dimensions.width > 400);
  assert.equal(Buffer.from(first.artifacts.png.data, "base64").subarray(0, 8).toString("hex"),
    "89504e470d0a1a0a");
  assert.match(first.artifacts.svg.data, /^<svg/);
  const scene = JSON.parse(first.artifacts.excalidraw.data);
  assert.ok(scene.elements.some((e) => e.text === "Prior practice"));
  const other = await render(fixture);
  assert.equal(first.artifacts.png.sha256, other.artifacts.png.sha256);
  await render({ ...base, type: "concept_map" });
  const { nodes, edges, ...simple } = base;
  for (const type of ["bar", "line"]) {
    const chart = await render({ ...simple, type, values: [
      { label: "Session 1", value: 73 }, { label: "Session 2", value: 88.5 },
    ] });
    assert.ok(JSON.parse(chart.artifacts.excalidraw.data).elements.some((e) => e.text === "73"));
  }
  const sketch = await render({ ...simple, type: "sketch", note: "metadata only",
    style: { background: "#fff4cb", hand_drawn: false }, primitives: [
    { id: "contour", shape: "line", x: 0.1, y: 0.2,
      points: [[0.1, 0.2], [0.7, 0.2], [0.3, 0.6]], rounded: true, closed: true, fill: "#3456ab" },
    { id: "stroke", shape: "freedraw", x: 0, y: 0, points: [[0.1, 0.4], [0.3, 0.5], [0.7, 0.3]] },
    { id: "ring", shape: "ellipse", x: 0.2, y: 0.3, width: 0.2, height: 0.2,
      angle: 0.3, opacity: 90, stroke_width: 5, stroke_style: "dotted" },
  ] });
  const drawing = JSON.parse(sketch.artifacts.excalidraw.data);
  assert.equal(drawing.appState.viewBackgroundColor, "#fff4cb");
  assert.deepEqual(drawing.elements.map((e) => e.id), ["sketch_contour", "sketch_stroke", "sketch_ring"]);
  const [contour, stroke, ring] = drawing.elements;
  assert.deepEqual(contour.points[0], contour.points.at(-1));
  assert.equal(contour.backgroundColor, "#3456ab");
  assert.equal(contour.roundness.type, 2);
  assert.equal(stroke.type, "freedraw");
  assert.equal(ring.width, ring.height);
  assert.equal(ring.angle, 0.3);
  assert.equal(ring.strokeWidth, 5);
  const edited = await render({ ...simple, type: "editable", scene,
    operations: [{ id: "label_two", text: "Control group" }] });
  assert.ok(JSON.parse(edited.artifacts.excalidraw.data).elements.some((e) => e.text === "Control group"));
});
