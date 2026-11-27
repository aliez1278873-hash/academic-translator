/**
 * 测试用 Node 模块解析钩子：让 Node 能直接运行本项目的 TypeScript 源码。
 *
 * 背景：项目源码使用 Vite 风格的**无扩展名导入**（`from '../types'`、`from '../utils'`），
 * 而 Node 的 ESM 解析要求显式扩展名。浏览器/打包器由 Vite 负责解析，
 * 但测试跑在 Node 里，因此这里补一个钩子，把无扩展名导入解析到实际的 `.ts` 文件。
 *
 * 这样测试就不依赖 esbuild / vitest，避免在受限环境中因无法 spawn 子进程
 * 导致 `npm test` 完全跑不起来。
 *
 * 由 tests/register.mjs 通过 module.register() 注册。
 */

import { existsSync, statSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';

/** 依次尝试的候选后缀（顺序即优先级）。 */
const CANDIDATE_SUFFIXES = ['.ts', '.tsx', '.js', '/index.ts', '/index.tsx', '/index.js'];

function isRelative(specifier) {
  return specifier.startsWith('./') || specifier.startsWith('../');
}

export async function resolve(specifier, context, nextResolve) {
  if (!isRelative(specifier)) {
    return nextResolve(specifier, context);
  }

  const parentUrl = context.parentURL ?? pathToFileURL(`${process.cwd()}/`).href;
  let basePath;
  try {
    basePath = fileURLToPath(new URL(specifier, parentUrl));
  } catch {
    return nextResolve(specifier, context);
  }

  // 已经是存在的文件：直接交给默认解析
  if (existsSync(basePath) && statSync(basePath).isFile()) {
    return nextResolve(specifier, context);
  }

  for (const suffix of CANDIDATE_SUFFIXES) {
    const candidate = `${basePath}${suffix}`;
    if (existsSync(candidate) && statSync(candidate).isFile()) {
      return { url: pathToFileURL(candidate).href, shortCircuit: true };
    }
  }

  // 找不到就交回默认解析，让 Node 抛出标准错误
  return nextResolve(specifier, context);
}
