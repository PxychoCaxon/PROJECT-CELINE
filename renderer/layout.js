const statusLabel = {
  hypothesis: "Hypothesis", interpretation: "Interpretation", contradiction: "Contradiction",
  unknown: "Unknown", hypothetical: "Scenario",
};

function wrap(text, width) {
  const lines = [];
  let line = "";
  for (let word of text.split(/\s+/)) {
    if (line && line.length + word.length + 1 > width) {
      lines.push(line);
      line = "";
    }
    while (word.length > width) {
      lines.push(word.slice(0, width));
      word = word.slice(width);
    }
    line += (line ? " " : "") + word;
  }
  return [...lines, line].join("\n");
}

function label(id, text, x, y, fontSize = 18) {
  return { id, type: "text", text, x, y, fontSize };
}

function line(id, type, points, extra = {}) {
  const [[x, y]] = points;
  return { id, type, x, y, points: points.map(([a, b]) => [a - x, b - y]), ...extra };
}

function diagram(spec) {
  const nodes = [...spec.nodes].sort((a, b) => {
    const left = a.group ?? "";
    const right = b.group ?? "";
    return left < right ? -1 : left > right ? 1 : 0;
  });
  const columns = spec.layout?.direction === "vertical" ? 2 : 4;
  const positions = new Map();
  const elements = [];
  const width = 260;
  const height = 130;
  for (const [index, node] of nodes.entries()) {
    const x = index % columns * 365;
    const y = Math.floor(index / columns) * 225 + 150;
    const annotation = [node.group, statusLabel[node.status]].filter(Boolean).join(" · ");
    const groupIds = ["node_" + node.id];
    positions.set(node.id, { x, y });
    elements.push({ id: "node_" + node.id, type: node.shape ?? "rectangle", x, y,
      width, height, backgroundColor: "#e7f5ff", fillStyle: "solid", groupIds });
    elements.push({ ...label("label_" + node.id, wrap(node.label, 24), x + 50, y + 30, 14), groupIds });
    if (annotation) elements.push(label("note_" + node.id, annotation, x, y - 26, 13));
  }
  const boundary = (p, dx, dy) => {
    const ratio = Math.max(Math.abs(dx) / (width / 2 + 7), Math.abs(dy) / (height / 2 + 7));
    return [p.x + width / 2 + dx / ratio, p.y + height / 2 + dy / ratio];
  };
  for (const [i, edge] of (spec.edges ?? []).entries()) {
    const a = positions.get(edge.from);
    const b = positions.get(edge.to);
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const start = boundary(a, dx, dy);
    const end = boundary(b, -dx, -dy);
    let points = [start, end];
    let captionX = (start[0] + end[0]) / 2;
    let captionY = (start[1] + end[1]) / 2;
    if (!dy && Math.abs(dx) > 365) {
      const routeY = a.y + height + 33 + i % 4 * 10;
      points = [[a.x + width / 2, a.y + height + 6], [a.x + width / 2, routeY],
        [b.x + width / 2, routeY], [b.x + width / 2, b.y + height + 6]];
      captionY = routeY;
    }
    const uncertain = statusLabel[edge.status];
    elements.unshift(line("edge_" + i, "arrow", points, {
      endArrowhead: "arrow", strokeStyle: uncertain ? "dashed" : edge.style ?? "solid",
    }));
    const caption = [edge.label, uncertain].filter(Boolean).join(" · ");
    if (caption) elements.push(label("edge_label_" + i, wrap(caption, 18),
      captionX - 44, captionY - 35 + (i % 2) * 12, 12));
  }
  return elements;
}

function chart(spec) {
  const values = spec.values.map((row) => row.value);
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const scale = (value) => 410 - (value - min) / (max - min || 1) * 240;
  const points = [];
  const width = 155;
  const elements = [line("axis", "line", [[0, scale(0)], [width * values.length, scale(0)]])];
  for (const [i, row] of spec.values.entries()) {
    const x = width / 2 + i * width;
    const y = scale(row.value);
    points.push([x, y]);
    elements.push(label("category_" + i, wrap(row.label, 16), x - 56, 440, 12));
    elements.push(label("value_" + i, String(row.value), x - 66, y - 24, 13));
    if (spec.type === "bar" && row.value) {
      elements.push({ id: "bar_" + i, type: "rectangle", x: x - 20, width: 40,
        y: Math.min(y, scale(0)), height: Math.abs(y - scale(0)),
        backgroundColor: "#a5d8ff", fillStyle: "solid" });
    } else {
      elements.push({ id: "point_" + i, type: "ellipse", x: x - 4, y: y - 4, width: 8, height: 8 });
    }
  }
  if (spec.type === "line") elements.unshift(line("series", "line", points));
  return elements;
}

function sketch(spec) {
  const scale = 1000;
  return spec.primitives.flatMap((item) => {
    const x = item.x * scale;
    const y = item.y * scale;
    const extra = { strokeColor: item.color ?? "#1e1e1e",
      backgroundColor: item.fill ?? "transparent", fillStyle: item.fill_style ?? "solid",
      strokeWidth: item.stroke_width ?? 2, strokeStyle: item.stroke_style ?? "solid",
      opacity: item.opacity ?? 100, angle: item.angle ?? 0,
      roundness: item.rounded ? { type: item.shape === "rectangle" ? 3 : 2 } : null,
      groupIds: item.group ? [item.group] : [] };
    if (item.shape === "text") return { ...label("sketch_" + item.id, wrap(item.label, 24), x, y), ...extra };
    if (item.points) {
      const points = item.points.map(([a, b]) => [a * scale, b * scale]);
      const [startX, startY] = points[0];
      const [endX, endY] = points.at(-1);
      if (item.closed && (startX !== endX || startY !== endY)) points.push(points[0]);
      const stroke = line("sketch_" + item.id, item.shape, points, extra);
      if (item.shape === "arrow") stroke.endArrowhead = "arrow";
      if (item.shape === "freedraw") {
        const xs = points.map(([px]) => px);
        const ys = points.map(([, py]) => py);
        stroke.width = Math.max(...xs) - Math.min(...xs);
        stroke.height = Math.max(...ys) - Math.min(...ys);
        stroke.pressures = [];
        stroke.simulatePressure = true;
        stroke.lastCommittedPoint = null;
      }
      return stroke;
    }
    const shape = { id: "sketch_" + item.id, type: item.shape, x, y,
      width: item.width * scale, height: item.height * scale, ...extra };
    return item.label ? [shape, label("sketch_label_" + item.id, wrap(item.label, 24), x + 8, y + 8, 14)] : shape;
  });
}

export function layout(spec) {
  if (spec.type === "editable") return spec.elements;
  const content = spec.type === "sketch" ? sketch(spec) : presentation(spec);
  return content.map((element) => ({
    roughness: spec.style?.hand_drawn === false ? 0 : 1,
    ...element,
  }));
}

function presentation(spec) {
  const heading = [label("drawing_title", wrap(spec.title, 65), 0, 0, 26)];
  if (spec.note) heading.push(label("drawing_note", wrap(spec.note, 76), 0, 68, 13));
  return [...heading, ...(["bar", "line"].includes(spec.type) ? chart(spec) : diagram(spec))];
}
