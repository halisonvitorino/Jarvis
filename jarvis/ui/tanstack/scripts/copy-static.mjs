import { cpSync, rmSync, existsSync, mkdirSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)));
const src = join(root, ".output", "public");
const dst = resolve(root, "..", "..", "ui", "static");

if (!existsSync(src)) {
  console.error(`Build output not found: ${src}`);
  process.exit(1);
}

if (!existsSync(dst)) mkdirSync(dst, { recursive: true });

// Remove apenas os arquivos do build anterior (assets/ e index.html),
// preservando _headers e outros arquivos manuais.
const assetsDir = join(dst, "assets");
if (existsSync(assetsDir)) rmSync(assetsDir, { recursive: true, force: true });
const indexHtml = join(dst, "index.html");
if (existsSync(indexHtml)) rmSync(indexHtml, { force: true });

// Copia o build novo.
cpSync(src, dst, { recursive: true });

console.log(`Copied ${src} -> ${dst}`);