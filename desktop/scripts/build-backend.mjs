import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("..", import.meta.url));
const project = path.resolve(desktop, "..");
const windows = process.platform === "win32";
const python = process.env.PYTHON || (windows ? "python" : "python3");
const venv = path.join(desktop, ".backend-venv");
const venvPython = path.join(venv, windows ? "Scripts/python.exe" : "bin/python");

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { stdio: "inherit", ...options });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${command} 执行失败（${result.status}）`);
  return result;
}

if (!existsSync(venvPython)) run(python, ["-m", "venv", venv]);
const dependencies = spawnSync(
  venvPython,
  ["-c", "import PyInstaller, oss2, PIL, requests, keyring"],
  { stdio: "ignore" },
);
if (dependencies.status !== 0) {
  run(venvPython, ["-m", "pip", "install", "-r", path.join(desktop, "backend-requirements.txt")]);
}

const moli = process.env.MOLI_PATH || spawnSync(windows ? "where" : "which", ["moli"], {
  encoding: "utf8",
}).stdout?.split(/\r?\n/)[0];
if (!moli || !existsSync(moli)) {
  throw new Error("未找到 moli；请安装后重试，或用 MOLI_PATH 指定当前平台可执行文件");
}
if (!existsSync(path.join(project, "vendor/1688-product-find/cli.py"))) {
  throw new Error("缺少 vendor/1688-product-find；无法保留 1688 找货流程");
}

const work = path.join(desktop, ".pyinstaller");
const output = path.join(desktop, "src-tauri", "resources", "backend");
mkdirSync(work, { recursive: true });
rmSync(output, { recursive: true, force: true });
mkdirSync(output, { recursive: true });
const separator = windows ? ";" : ":";
const args = [
  "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
  "--name", "ozon-backend", "--distpath", output, "--workpath", work,
  "--specpath", work, "--hidden-import", "review_server",
  "--hidden-import", "requests", "--hidden-import", "keyring",
  "--collect-all", "keyring", "--add-binary", `${moli}${separator}.`,
];

function addData(source, destination) {
  args.push("--add-data", `${path.join(project, source)}${separator}${destination}`);
}

addData("prompts", "prompts");
addData("fonts", "fonts");
addData("vendor/1688-product-find/cli.py", "vendor/1688-product-find");
addData("vendor/1688-product-find/requirements.txt", "vendor/1688-product-find");
addData("vendor/1688-product-find/scripts", "vendor/1688-product-find/scripts");
for (const name of [
  "categories-leaf.json", "category-tree-ru.json", "selection-whitelist.json",
]) addData(`data/${name}`, "data");
if (windows) args.push("--noconsole");
args.push(path.join(project, "desktop_backend.py"));

run(venvPython, args, { cwd: project });
const executable = path.join(output, "ozon-backend", windows ? "ozon-backend.exe" : "ozon-backend");
if (!existsSync(executable)) throw new Error("PyInstaller 未生成后端可执行文件");
console.log(`内置后端已生成：${executable}`);
