// dwasm prototype entry point (the D compiler).
const arg = process.argv[2];
if (arg === "--version") {
  console.log("dwasm 0.1.0-proto");
} else {
  console.log("dwasm: prototype ready");
}
