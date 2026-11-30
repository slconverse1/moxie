// Runs a moxie WebAssembly module: node run.js FILE.wasm. The module imports env.print(Int) and exports main().
const fs = require("fs");
const bytes = fs.readFileSync(process.argv[2]);
const env = { print: (x) => { process.stdout.write(x.toString() + "\n"); } };
WebAssembly.instantiate(bytes, { env }).then(({ instance }) => instance.exports.main()).catch((e) => {
  process.stderr.write("trap: " + e.message + "\n");
  process.exit(1);
});
