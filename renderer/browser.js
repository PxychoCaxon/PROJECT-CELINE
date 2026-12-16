import { convertToExcalidrawElements, exportToCanvas, exportToSvg, restoreElements,
  serializeAsJSON } from "@excalidraw/excalidraw";

function seed(id) {
  let hash = 2166136261;
  for (const char of id) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
  return (hash >>> 1) || 1;
}

function generateElements(source) {
  const ordinary = convertToExcalidrawElements(
    source.filter((e) => e.type !== "freedraw"), { regenerateIds: false },
  );
  const converted = new Map(ordinary.map((e) => [e.id, e]));
  const ordered = source.map((e) => ({
    ...(e.type === "freedraw" ? e : converted.get(e.id)),
    index: null, seed: seed(e.id), versionNonce: seed(e.id), updated: 1,
  }));
  return restoreElements(ordered, null);
}

globalThis.renderDrawing = async ({ source, editable, formats, theme, background }) => {
  const elements = editable ? restoreElements(source, null, { refreshDimensions: true }) : generateElements(source);
  const appState = { viewBackgroundColor: background, exportBackground: true,
    exportWithDarkMode: theme === "dark", exportEmbedScene: false };
  const options = { elements, appState, files: {}, exportPadding: 22 };
  const canvas = await exportToCanvas({
    ...options,
    getDimensions: (width, height) => {
      if (!width || !height || width > 2400 || height > 2000) throw Error("resource_limit");
      return { width, height, scale: 1 };
    },
  });
  const pixels = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
  let differing = 0;
  for (let i = 4; i < pixels.length && differing < 16; i += 4) {
    if (pixels[i] !== pixels[0] || pixels[i + 1] !== pixels[1] || pixels[i + 2] !== pixels[2]) differing++;
  }
  if (differing < 16) throw Error("empty_export");
  const output = {};
  if (formats.includes("png")) output.png = canvas.toDataURL("image/png").split(",")[1];
  if (formats.includes("svg")) output.svg = (await exportToSvg(options)).outerHTML;
  if (formats.includes("excalidraw")) output.excalidraw = serializeAsJSON(elements, appState, {}, "local");
  return { dimensions: { width: canvas.width, height: canvas.height }, output };
};
