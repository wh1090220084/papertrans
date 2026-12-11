// Render a batch of TeX expressions to the HTML CSDN stores in `content`.
//
// CSDN's own editor pre-renders math with KaTeX and never writes a bare `$...$`
// into the stored HTML, so the reading page has nothing to typeset unless we do
// the same. One subprocess call per document keeps this cheap: the alternative
// is starting Node once per formula.
//
// Input:  [{"tex": "q_i^{ins}", "display": false}, ...]
// Output: ["<span class=\"katex\">...</span>", null, ...]  (null = KaTeX refused)

import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "../frontend/"));
const katex = require("katex");

let raw = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  raw += chunk;
});
process.stdin.on("end", () => {
  let items = [];
  try {
    items = JSON.parse(raw || "[]");
  } catch (error) {
    process.stderr.write(`invalid input: ${error.message}\n`);
    process.exit(2);
  }

  const rendered = items.map((item) => {
    try {
      return katex.renderToString(String(item.tex ?? ""), {
        displayMode: Boolean(item.display),
        throwOnError: true,
        strict: "ignore",
        output: "htmlAndMathml",
      });
    } catch (error) {
      return null;
    }
  });

  process.stdout.write(JSON.stringify(rendered));
});
