export const types = ["flowchart", "concept_map", "comparison", "timeline",
  "condition_map", "hypothesis", "bar", "line", "sketch", "editable"];
const primitives = ["rectangle", "ellipse", "diamond", "text", "line", "arrow", "freedraw"];
const paths = ["line", "arrow", "freedraw"];
const maxSketchElements = 128;
const maxPathPoints = 96;
const maxSketchPoints = 1536;
const fillStyles = ["solid", "hachure", "cross-hatch", "zigzag"];
const strokeStyles = ["solid", "dashed", "dotted"];
const statuses = ["observed", "measured", "supported", "interpretation", "hypothesis",
  "contradiction", "unknown", "hypothetical", "creative"];
const formats = ["png", "svg", "excalidraw"];

export class RenderError extends Error {
  constructor(code, message, status = 422) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

function check(ok, message) {
  if (!ok) throw new RenderError("invalid_specification", message);
}

function object(value, allowed) {
  check(value && typeof value === "object" && !Array.isArray(value) &&
    Object.keys(value).every((key) => allowed.includes(key)), "Unknown or invalid fields");
}

function list(value, max, min = 0) {
  check(Array.isArray(value) && value.length >= min, "Expected a populated array");
  if (value.length > max) throw new RenderError("resource_limit", "Too many entries", 413);
  return value;
}

function plain(value, max, multiline = false) {
  check(typeof value === "string" && value.trim() && [...value].length <= max &&
    !/[<>\u0000-\u001f\u007f]/u.test(multiline ? value.replaceAll("\n", "") : value), "Invalid plain text");
}

function id(value, max = 64) {
  check(typeof value === "string" && value.length <= max && /^[a-zA-Z0-9_-]+$/u.test(value)
    && !/\s/u.test(value), "Invalid identifier");
}

function color(value, transparent = false) {
  check(typeof value === "string" && (transparent && value === "transparent" ||
    value.length === 7 && /^#[\da-f]{6}$/i.test(value)), "Invalid drawing color");
}

function within(value, lo, hi) {
  check(Number.isFinite(value) && value >= lo && value <= hi, "Invalid geometry or value");
}

const sceneKeys = ["id", "type", "x", "y", "width", "height", "angle", "strokeColor",
  "backgroundColor", "fillStyle", "strokeWidth", "strokeStyle", "roughness", "opacity",
  "groupIds", "frameId", "index", "roundness", "seed", "version", "versionNonce", "isDeleted",
  "boundElements", "updated", "link", "locked", "fontSize", "fontFamily", "text", "textAlign",
  "verticalAlign", "containerId", "originalText", "autoResize", "lineHeight", "points",
  "startBinding", "endBinding", "startArrowhead", "endArrowhead", "lastCommittedPoint",
  "pressures", "simulatePressure", "elbowed"];

function editable(scene) {
  object(scene, ["type", "version", "source", "elements", "appState", "files"]);
  check(scene.type === "excalidraw" && scene.version === 2, "Unsupported scene version");
  object(scene.files ?? {}, []);
  if (scene.appState?.viewBackgroundColor !== undefined) color(scene.appState.viewBackgroundColor);
  const ids = new Set();
  const elements = [];
  for (const e of list(scene.elements, 128, 1)) {
    check(e && typeof e === "object" && !Array.isArray(e), "Invalid scene element");
    id(e.id);
    check(!ids.has(e.id), "Duplicate identifier");
    ids.add(e.id);
    check(primitives.includes(e.type) && !e.link && !e.fileId && !e.frameId,
      "Unsupported editable element");
    if (e.isDeleted === true) continue;
    for (const key of ["x", "y"]) within(e[key], -2048, 2048);
    for (const key of ["width", "height"]) within(e[key], 0, 2048);
    within(e.angle ?? 0, -7, 7);
    if (e.type === "text") {
      plain(e.text, 240, true);
      within(e.fontSize, 8, 96);
    }
    for (const key of ["strokeColor", "backgroundColor"]) {
      color(e[key], true);
    }
    const clean = Object.fromEntries(sceneKeys.filter((key) => e[key] !== undefined)
      .map((key) => [key, e[key]]));
    for (const key of ["startBinding", "endBinding", "roundness"]) {
      if (clean[key] != null) {
        const value = clean[key];
        object(value, key === "roundness" ? ["type", "value"] : ["elementId", "focus", "gap"]);
        for (const [field, item] of Object.entries(value)) {
          if (field === "elementId") id(item);
          else within(item, -2048, 2048);
        }
      }
    }
    for (const group of list(e.groupIds ?? [], 8)) id(group);
    if (e.points) for (const point of list(e.points, maxPathPoints + 1, 2)) coordinates(point, -2048, 2048);
    if (e.pressures) for (const pressure of list(e.pressures, 96)) within(pressure, 0, 1);
    for (const target of list(e.boundElements ?? [], 32)) {
      object(target, ["id", "type"]);
      id(target.id);
      check(["arrow", "text"].includes(target.type), "Unsupported binding");
    }
    if (e.lastCommittedPoint != null) coordinates(e.lastCommittedPoint, -2048, 2048);
    if (e.containerId != null) id(e.containerId);
    if (e.originalText != null) plain(e.originalText, 240, true);
    const numbers = { strokeWidth: [0.25, 12], roughness: [0, 3], opacity: [1, 100],
      seed: [0, 2147483647], version: [0, Number.MAX_SAFE_INTEGER], versionNonce: [0, 2147483647],
      updated: [0, Number.MAX_SAFE_INTEGER], lineHeight: [0.8, 2.5], fontFamily: [1, 10] };
    for (const [key, [low, high]] of Object.entries(numbers)) {
      if (e[key] !== undefined) within(e[key], low, high);
    }
    for (const [key, options] of Object.entries({
      fillStyle: fillStyles,
      strokeStyle: strokeStyles, textAlign: ["left", "center", "right"],
      verticalAlign: ["top", "middle", "bottom"], startArrowhead: ["arrow", "triangle", "dot", "bar"],
      endArrowhead: ["arrow", "triangle", "dot", "bar"],
    })) if (e[key] != null) check(options.includes(e[key]), "Invalid scene style");
    for (const key of ["isDeleted", "locked", "autoResize", "simulatePressure", "elbowed"]) {
      if (e[key] !== undefined) check(typeof e[key] === "boolean", "Invalid scene flag");
    }
    if (e.index != null) id(e.index);
    elements.push(clean);
  }
  const live = new Set(elements.map((e) => e.id));
  check(live.size > 0, "Empty editable scene");
  for (const e of elements) {
    const links = [e.containerId, e.startBinding?.elementId, e.endBinding?.elementId,
      ...(e.boundElements ?? []).map((target) => target.id)];
    check(links.every((ref) => ref == null || live.has(ref)), "Missing binding target");
  }
  return elements;
}

function coordinates(point, lo, hi) {
  check(Array.isArray(point) && point.length === 2, "Invalid point");
  for (const coordinate of point) within(coordinate, lo, hi);
}

export function validate(raw) {
  object(raw, ["schema_version", "request_id", "type", "title", "formats", "style", "layout",
    "nodes", "edges", "values", "primitives", "scene", "operations", "note"]);
  check(raw.schema_version === 1, "Unsupported specification version");
  id(raw.request_id);
  plain(raw.title, 120);
  if (raw.note !== undefined) plain(raw.note, 180);
  if (!types.includes(raw.type)) throw new RenderError("unsupported_operation", "Unsupported drawing type");
  const expected = raw.type === "editable" ? ["scene", "operations"] : raw.type === "sketch" ?
    ["primitives"] : ["bar", "line"].includes(raw.type) ? ["values"] : ["nodes", "edges"];
  for (const key of ["scene", "operations", "primitives", "values", "nodes", "edges"]) {
    check(raw[key] === undefined || expected.includes(key), "Content does not match drawing type");
  }
  const output = list(raw.formats, 3, 1);
  check(new Set(output).size === output.length && output.every((f) => formats.includes(f)), "Invalid formats");
  if (raw.style !== undefined) {
    object(raw.style, ["theme", "hand_drawn", "background"]);
    check([undefined, "light", "dark"].includes(raw.style.theme) &&
      [undefined, true, false].includes(raw.style.hand_drawn), "Invalid style");
    if (raw.style.background !== undefined) {
      check(raw.type === "sketch", "Background requires a sketch");
      color(raw.style.background);
    }
  }
  if (raw.layout !== undefined) {
    object(raw.layout, ["direction"]);
    check(["horizontal", "vertical"].includes(raw.layout.direction), "Invalid layout direction");
  }
  if (raw.type === "editable") {
    const elements = editable(raw.scene);
    const byId = new Map(elements.map((e) => [e.id, e]));
    for (const op of list(raw.operations ?? [], 12)) {
      object(op, ["id", "text", "color", "dx", "dy"]);
      const e = byId.get(op.id);
      check(e, "Unknown editable target");
      if (op.text !== undefined) {
        check(e.type === "text", "Text edits require a text element");
        plain(op.text, 160);
        e.text = e.originalText = op.text;
        e.autoResize = true;
      }
      if (op.color !== undefined) {
        color(op.color, true);
        e.strokeColor = op.color;
      }
      for (const [key, delta] of [["x", op.dx], ["y", op.dy]]) {
        if (delta === undefined) continue;
        check(!e.containerId && !e.boundElements?.length && !e.startBinding && !e.endBinding,
          "Bound elements cannot be moved independently");
        within(delta, -600, 600);
        within(e[key] + delta, -2048, 2048);
        e[key] += delta;
      }
    }
    return { ...raw, elements };
  }
  if (raw.type === "bar" || raw.type === "line") {
    for (const row of list(raw.values, 12, raw.type === "line" ? 2 : 1)) {
      object(row, ["label", "value"]);
      plain(row.label, 45);
      within(row.value, -1e9, 1e9);
    }
    return raw;
  }
  const ids = new Set();
  let totalPoints = 0;
  let labels = 0;
  const entries = raw.type === "sketch" ? raw.primitives : raw.nodes;
  for (const entry of list(entries, raw.type === "sketch" ? maxSketchElements : 16, 1)) {
    if (raw.type === "sketch") {
      object(entry, ["id", "shape", "label", "x", "y", "width", "height", "points", "color",
        "group", "fill", "fill_style", "stroke_width", "stroke_style", "opacity", "angle", "rounded", "closed"]);
      check(primitives.includes(entry.shape), "Unsupported primitive");
      within(entry.x, 0, 1);
      within(entry.y, 0, 1);
      if (entry.rounded !== undefined) {
        check(typeof entry.rounded === "boolean" && ["rectangle", "line", "arrow"].includes(entry.shape),
          "Invalid rounded element");
      }
      if (entry.closed !== undefined) {
        check(typeof entry.closed === "boolean" && entry.shape === "line", "Invalid closed contour");
      }
      if (paths.includes(entry.shape)) {
        for (const key of ["width", "height"]) if (entry[key] !== undefined) within(entry[key], 0, 1);
        for (const point of list(entry.points, maxPathPoints, entry.closed ? 3 : 2)) coordinates(point, 0, 1);
        const [x, y] = entry.points[0];
        check(entry.points.some(([px, py]) => px !== x || py !== y), "Empty drawing path");
        const [endX, endY] = entry.points.at(-1);
        totalPoints += entry.points.length + Number(entry.closed === true && (endX !== x || endY !== y));
      } else if (entry.points !== undefined || entry.shape === "text") {
        check(entry.points === undefined && entry.width === undefined && entry.height === undefined,
          "Invalid drawing dimensions");
      } else {
        within(entry.width, 0.015, 1 - entry.x);
        within(entry.height, 0.015, 1 - entry.y);
        labels += Number(entry.label !== undefined);
      }
      for (const key of ["color", "fill"]) if (entry[key] !== undefined) color(entry[key], true);
      check([undefined, ...fillStyles].includes(entry.fill_style), "Invalid fill style");
      check([undefined, ...strokeStyles].includes(entry.stroke_style), "Invalid stroke style");
      if (entry.stroke_width !== undefined) within(entry.stroke_width, 1, 8);
      if (entry.opacity !== undefined) within(entry.opacity, 1, 100);
      if (entry.angle !== undefined) within(entry.angle, -Math.PI, Math.PI);
      if (entry.group !== undefined) id(entry.group, 48);
      if (entry.label !== undefined || entry.shape === "text") plain(entry.label, 100);
    } else {
      object(entry, ["id", "label", "shape", "status", "group"]);
      check([undefined, "rectangle", "ellipse", "diamond"].includes(entry.shape), "Unsupported node shape");
      if (entry.group !== undefined) plain(entry.group, 24);
      if (entry.status !== undefined) check(statuses.includes(entry.status), "Unknown evidential status");
      plain(entry.label, 100);
    }
    id(entry.id, 48);
    check(!ids.has(entry.id), "Duplicate identifier");
    ids.add(entry.id);
  }
  if (raw.type === "sketch" && entries.length + labels > maxSketchElements) {
    throw new RenderError("resource_limit", "Too many sketch elements", 413);
  }
  if (totalPoints > maxSketchPoints) throw new RenderError("resource_limit", "Too many sketch points", 413);
  if (raw.type !== "sketch") {
    const connections = new Set();
    for (const edge of list(raw.edges ?? [], 28)) {
      object(edge, ["from", "to", "label", "style", "status"]);
      check(ids.has(edge.from) && ids.has(edge.to) && edge.from !== edge.to, "Invalid edge reference");
      const key = edge.from + ":" + edge.to;
      check(!connections.has(key), "Duplicate edge");
      connections.add(key);
      if (edge.label !== undefined) plain(edge.label, 36);
      if (edge.status !== undefined) check(statuses.includes(edge.status), "Unknown evidential status");
      check([undefined, "solid", "dashed"].includes(edge.style), "Invalid edge style");
    }
  }
  return raw;
}
