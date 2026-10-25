import { TestgenHttpJudge } from './http-adapter.mjs';

export const judgeService = new TestgenHttpJudge();

export async function judgeWithTestgen(submission, tests) {
  return judgeService.evaluate(submission, tests);
}
