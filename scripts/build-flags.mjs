import { copyFile, mkdir, readdir } from "node:fs/promises";
import { join, resolve } from "node:path";

const root = process.cwd();
const countrySource = resolve(root, "node_modules/flag-icons/flags/4x3");
const emojiSource = resolve(root, "node_modules/@twemoji/svg");
const outputRoot = resolve(root, "web/assets/flags");
const countryOutput = join(outputRoot, "countries");
const emojiOutput = join(outputRoot, "emoji");

await mkdir(countryOutput, { recursive: true });
await mkdir(emojiOutput, { recursive: true });

const countryFiles = (await readdir(countrySource)).filter((file) =>
  /^[a-z0-9-]+\\.svg$/i.test(file)
);
if (!countryFiles.includes("us.svg") || !countryFiles.includes("un.svg") ||
    !countryFiles.includes("gb-eng.svg")) {
  throw new Error("The flag-icons package is missing required country or regional SVG assets.");
}
await Promise.all(
  countryFiles.map((file) =>
    copyFile(join(countrySource, file), join(countryOutput, file))
  )
);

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
await Promise.all(
  specialEmojiFiles.map((file) =>
    copyFile(join(emojiSource, file), join(emojiOutput, file))
  )
);

console.log(
  `Bundled ${countryFiles.length} country/regional flags and ${specialEmojiFiles.length} special flag emojis.`
);
