/**
 * 构建前端：调用 vite build，产出 frontend/dist。
 *
 * 产物会被 backend/main.py 直接托管（同源），因此 Electron 只需加载一个 http URL。
 */

const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const desktopDir = path.resolve(__dirname, '..');
const frontendDir = path.resolve(desktopDir, '..', 'frontend');
const distDir = path.join(frontendDir, 'dist');

function run(command, args, cwd) {
  console.log(`\n$ ${command} ${args.join(' ')}`);
  const result = spawnSync(command, args, { cwd, stdio: 'inherit', shell: true });
  if (result.status !== 0) {
    console.error(`\n命令失败（exit ${result.status}）：${command}`);
    process.exit(result.status ?? 1);
  }
}

console.log('=== 构建前端 ===');
if (!fs.existsSync(path.join(frontendDir, 'node_modules'))) {
  console.error(`前端依赖未安装，请先执行：\n  cd "${frontendDir}" && npm install`);
  process.exit(1);
}

run('npm', ['run', 'build'], frontendDir);

if (!fs.existsSync(path.join(distDir, 'index.html'))) {
  console.error('构建完成但未找到 dist/index.html，请检查 vite 配置。');
  process.exit(1);
}
console.log(`\n前端构建完成：${distDir}`);
