import { readFile, readdir, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { Script } from "node:vm";

const root = process.cwd();
const countrySource = resolve(root, "node_modules/flag-icons/flags/4x3");
const emojiSource = resolve(root, "node_modules/@twemoji/svg");
const htmlPath = resolve(root, "web/lobby.html");

const countryFiles = (await readdir(countrySource)).filter((file) =>
  /^[a-z0-9-]+\.svg$/i.test(file)
);
if (!countryFiles.includes("us.svg") || !countryFiles.includes("un.svg") ||
    !countryFiles.includes("gb-eng.svg")) {
  throw new Error("The flag-icons package is missing required country or regional SVG assets.");
}

const specialEmojiFiles = [
  "1f38c.svg",
  "1f3c1.svg",
  "1f3f3.svg",
  "1f3f3-fe0f-200d-1f308.svg",
  "1f3f3-fe0f-200d-26a7-fe0f.svg",
  "1f3f4.svg",
  "1f3f4-200d-2620-fe0f.svg",
  "1f6a9.svg"
];

const svgData = {};
for (const file of countryFiles) {
  const svg = await readFile(join(countrySource, file));
  svgData["country:" + file.slice(0, -4)] =
    "data:image/svg+xml;base64," + svg.toString("base64");
}
for (const file of specialEmojiFiles) {
  const svg = await readFile(join(emojiSource, file));
  svgData["emoji:" + file.slice(0, -4)] =
    "data:image/svg+xml;base64," + svg.toString("base64");
}

const html = await readFile(htmlPath, "utf8");
const flagConverterDefinitions = [...html.matchAll(/function\s+countryFlagEmoji\s*\(/g)];
if (flagConverterDefinitions.length !== 1) {
  throw new Error(
    "Expected exactly one countryFlagEmoji() definition; found " +
    flagConverterDefinitions.length + ". Duplicate declarations can override the valid flag converter."
  );
}
const flagConverterStart = flagConverterDefinitions[0].index;
const flagConverterEnd = html.indexOf("\n}", flagConverterStart);
const flagConverterBody = html.slice(flagConverterStart, flagConverterEnd);
if (!flagConverterBody.includes("code.toUpperCase()")) {
  throw new Error(
    "countryFlagEmoji() must uppercase ISO country codes before converting them to regional indicator symbols."
  );
}
const start = "<!-- FLAG_SVG_DATA_START -->";
const end = "<!-- FLAG_SVG_DATA_END -->";
if (!html.includes(start) || !html.includes(end)) {
  throw new Error("The HTML flag-data insertion markers are missing.");
}
const embedded = start +
  "\n<script id=\"bundled-flag-svg-data\">window.FLAG_SVG_DATA=" +
  JSON.stringify(svgData) +
  ";</script>\n" + end;
const nextHtml = html.replace(
  /<!-- FLAG_SVG_DATA_START -->[\s\S]*?<!-- FLAG_SVG_DATA_END -->/,
  embedded
);

// Parse every inline script before deployment so composer changes cannot ship
// with a JavaScript syntax error hidden in the static HTML.
const inlineScripts = [...nextHtml.matchAll(/<script\\b[^>]*>([\\s\\S]*?)<\\/script>/gi)];
if (!inlineScripts.length) {
  throw new Error("No inline scripts were found in web/lobby.html.");
}
for (const [index, match] of inlineScripts.entries()) {
  new Script(match[1], { filename: "web/lobby.html:inline-script-" + (index + 1) });
}
if (!/id="msg" class="composer-editor"[^>]*contenteditable="true"/.test(nextHtml) ||
    /composerFlags|composer-flag-preview/.test(nextHtml)) {
  throw new Error("The composer must use inline editable flag tokens, not a detached flag preview.");
}
await writeFile(htmlPath, nextHtml, "utf8");

console.log(
  "Embedded " + countryFiles.length + " country/regional flags and " +
  specialEmojiFiles.length + " special flags as self-contained SVG data in lobby.html."
);
