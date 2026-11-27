/**
 * 极简测试框架。
 *
 * 为什么不直接上 vitest：本项目的前端构建依赖 esbuild，而 esbuild 需要以管道
 * 方式 spawn 子进程；在某些受限环境（含本仓库的开发容器）中该操作会被拒绝。
 * Node 24 原生支持 TypeScript 类型擦除，因此这里用一个零依赖的 runner，
 * 保证 `npm test` 在任何环境下都能真正跑起来、而不是被跳过。
 *
 * 用法：
 *   import { test, assertEqual, assert, run } from '../../../tests/runner.ts';
 *   test('...', () => { assertEqual(1, 1); });
 *   await run();
 */

interface TestCase {
  name: string;
  fn: () => void | Promise<void>;
}

const cases: TestCase[] = [];
let currentSuite = '';

export function describe(name: string, fn: () => void): void {
  const previous = currentSuite;
  currentSuite = previous ? `${previous} › ${name}` : name;
  fn();
  currentSuite = previous;
}

export function test(name: string, fn: () => void | Promise<void>): void {
  cases.push({ name: currentSuite ? `${currentSuite} › ${name}` : name, fn });
}

export function assert(condition: unknown, message = '断言失败'): asserts condition {
  if (!condition) throw new Error(message);
}

export function assertEqual<T>(actual: T, expected: T, message?: string): void {
  const a = JSON.stringify(actual);
  const b = JSON.stringify(expected);
  if (a !== b) {
    throw new Error(`${message ?? '值不相等'}\n  实际: ${a}\n  期望: ${b}`);
  }
}

export function assertDeepEqual(actual: unknown, expected: unknown, message?: string): void {
  assertEqual(actual, expected, message);
}

export function assertThrows(fn: () => unknown, message?: string): void {
  let threw = false;
  try {
    fn();
  } catch {
    threw = true;
  }
  assert(threw, message ?? '期望抛出异常但没有');
}

export async function run(): Promise<void> {
  let passed = 0;
  const failures: Array<{ name: string; error: unknown }> = [];

  for (const testCase of cases) {
    try {
      await testCase.fn();
      passed += 1;
      process.stdout.write(`  \u001b[32m✓\u001b[0m ${testCase.name}\n`);
    } catch (error) {
      failures.push({ name: testCase.name, error });
      process.stdout.write(`  \u001b[31m✗\u001b[0m ${testCase.name}\n`);
    }
  }

  process.stdout.write(`\n${passed}/${cases.length} 个测试通过\n`);

  if (failures.length > 0) {
    process.stdout.write('\n失败详情：\n');
    for (const failure of failures) {
      const message =
        failure.error instanceof Error ? failure.error.message : String(failure.error);
      process.stdout.write(`\n\u001b[31m${failure.name}\u001b[0m\n${message}\n`);
    }
    process.exitCode = 1;
  }
}
