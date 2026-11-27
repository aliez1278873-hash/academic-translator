/**
 * 注册测试用的 TypeScript 解析钩子。
 * 用法：node --experimental-strip-types --import ./tests/register.mjs tests/xxx.test.ts
 */

import { register } from 'node:module';

register('./ts-resolver.mjs', import.meta.url);
