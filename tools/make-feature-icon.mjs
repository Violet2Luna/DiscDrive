// Builds a README icon: a Material Symbols glyph on an M3 Expressive shape.
// Usage: node tools/make-feature-icon.mjs <icon.svg> <flower|sunny|cookie|circle> <light|dark> <output.svg>
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";

const [, , iconPath, shape = "flower", mode = "light", outPath] = process.argv;
if (!iconPath || !outPath) {
  console.error(
    "Usage: node tools/make-feature-icon.mjs <icon.svg> <flower|sunny|cookie|circle> <light|dark> <output.svg>",
  );
  process.exit(1);
}

const palette = JSON.parse(
  readFileSync(new URL("../src/discdrive/static/palette.json", import.meta.url), "utf8"),
);
const colors = palette[mode];
if (!colors) throw new Error(`Unknown palette mode: ${mode}`);
const background = colors.primaryContainer;
const foreground = colors.onPrimaryContainer;

const svg = readFileSync(iconPath, "utf8");
const viewBox = svg.match(/viewBox="([^"]+)"/);
if (!viewBox) throw new Error("Icon SVG is missing a viewBox");
const [minX, minY, width, height] = viewBox[1].trim().split(/\s+/).map(Number);
const paths = [...svg.matchAll(/<path[^>]*\sd="([^"]+)"/g)].map((match) => match[1]);
if (paths.length === 0) throw new Error('No <path d="..."> found in the icon SVG');

// The glyph occupies a 28px square centred in a 56x56 canvas.
const ICON_BOX = 28;
const scale = ICON_BOX / Math.max(width, height);
const translateX = (56 - width * scale) / 2 - minX * scale;
const translateY = (56 - height * scale) / 2 - minY * scale;

function shapeSvg(kind) {
  if (kind === "circle") return '<circle cx="28" cy="28" r="26"/>';
  const lobes = { flower: 4, sunny: 8, cookie: 12 }[kind] ?? 4;
  const depth = { flower: 0.2, sunny: 0.14, cookie: 0.07 }[kind] ?? 0.2;
  const radius = 26;
  const points = [];
  for (let i = 0; i < 120; i += 1) {
    const angle = (i / 120) * Math.PI * 2;
    const r = radius * (1 - depth + depth * Math.cos(lobes * angle));
    points.push(
      `${(28 + r * Math.cos(angle)).toFixed(2)} ${(28 + r * Math.sin(angle)).toFixed(2)}`,
    );
  }
  return `<path d="M${points.join("L")}Z"/>`;
}

const output = `<svg xmlns="http://www.w3.org/2000/svg" width="56" height="56" viewBox="0 0 56 56" aria-hidden="true">
  <g fill="${background}">${shapeSvg(shape)}</g>
  <g fill="${foreground}" transform="translate(${translateX.toFixed(4)} ${translateY.toFixed(4)}) scale(${scale.toFixed(6)})">
${paths.map((d) => `    <path d="${d}"/>`).join("\n")}
  </g>
</svg>
`;

mkdirSync(dirname(outPath), { recursive: true });
writeFileSync(outPath, output);
console.log(`OK -> ${outPath} (${mode}, ${shape})`);
