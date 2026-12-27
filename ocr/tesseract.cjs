const path = require("node:path");
const fs = require("node:fs");
const { createWorker } = require("tesseract.js");

async function main() {
  const args = process.argv.slice(2);
  const langPath = process.env.BMC_TESSDATA || path.join(__dirname, "tessdata");
  if (args[0] === "--version") {
    console.log("Tesseract.js " + require("tesseract.js/package.json").version);
    return;
  }
  if (args[0] === "--list-langs") {
    const languages = fs.readdirSync(langPath)
      .filter(name => name.endsWith(".traineddata"))
      .map(name => name.replace(".traineddata", ""));
    console.log("Available languages:");
    console.log(languages.join("\n"));
    return;
  }
  const language = args[args.indexOf("-l") + 1];
  for (const model of language.split("+")) {
    fs.accessSync(path.join(langPath, model + ".traineddata"));
  }
  const worker = await createWorker(language, 1, {
    langPath, gzip: false, cacheMethod: "none",
  });
  try {
    await worker.setParameters({ tessedit_pageseg_mode: "3" });
    const { data } = await worker.recognize(args[0], {}, { text: false, tsv: true });
    process.stdout.write("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n" + data.tsv);
  } finally {
    await worker.terminate();
  }
}
main().catch(error => {
  console.error(error.message);
  process.exit(1);
});

