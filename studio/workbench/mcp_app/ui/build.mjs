import { build } from "esbuild";
import fs from "node:fs";
import path from "node:path";

const uiDir = path.resolve(import.meta.dirname);
const distDir = path.resolve(uiDir, "../dist");
fs.mkdirSync(distDir, { recursive: true });

const jsResult = await build({
  entryPoints: [path.join(uiDir, "src/app.js")],
  bundle: true,
  format: "iife",
  minify: true,
  write: false,
  target: ["es2020"],
});

const jsCode = jsResult.outputFiles[0].text.replace(/<\/script/gi, "<\\/script");
const cssCode = fs.readFileSync(path.join(uiDir, "src/styles.css"), "utf8");

const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>即梦出片工作台</title>
  <style>${cssCode}</style>
</head>
<body>
  <div id="root" class="shell">
    <div class="loading">正在连接即梦出片工作台...</div>
  </div>
  <script>${jsCode}</script>
</body>
</html>
`;

const outFile = path.join(distDir, "app.html");
fs.writeFileSync(outFile, html, "utf8");
console.log(`Built ${outFile} (${(Buffer.byteLength(html, "utf8") / 1024).toFixed(1)} KB)`);
