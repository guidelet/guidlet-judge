import assert from 'node:assert/strict';
import test from 'node:test';
import { TestgenHttpJudge } from '../services/judge/http-adapter.mjs';

const submission = { language: 'java', source: 'class Main {}', time_limit_ms: 1000, memory_limit_mb: 256, checker_type: 'token' };
const tests = [{ id: 't1', input_text: '1 2', expected_output: '3', hidden: 1 }];

test('HTTP judge sends ONLINE_JUDGE and service key without local process access', async () => {
  const adapter = new TestgenHttpJudge({ baseUrl: 'http://testgen:8000/', apiKey: 'test-only',
    fetchImpl: async (url, options) => {
      assert.equal(url, 'http://testgen:8000/v1/judge/evaluate');
      assert.equal(options.headers['X-API-Key'], 'test-only');
      const body = JSON.parse(options.body);
      assert.equal(body.mode, 'ONLINE_JUDGE');
      assert.equal(body.language, 'java');
      assert.deepEqual(body.tests, [{ id: 't1', input_text: '1 2', expected_output: '3' }]);
      return Response.json({ mode: 'ONLINE_JUDGE', results: [{ id: 't1', verdict: 'AC', elapsedMs: 3, stdout: '3', stderr: '' }] });
    } });
  assert.equal((await adapter.evaluate(submission, tests)).results[0].verdict, 'AC');
});

test('judge rejects missing results instead of reporting AC', async () => {
  const adapter = new TestgenHttpJudge({ fetchImpl: async () => Response.json({ mode: 'ONLINE_JUDGE', results: [] }) });
  await assert.rejects(adapter.evaluate(submission, tests), /Incomplete/);
});

test('judge reports service failure and compiler failure distinctly', async () => {
  const unavailable = new TestgenHttpJudge({ fetchImpl: async () => new Response('busy', { status: 503 }) });
  await assert.rejects(unavailable.evaluate(submission, tests), /503/);
  const compiler = new TestgenHttpJudge({ fetchImpl: async () => Response.json({ mode: 'ONLINE_JUDGE', compileError: 'syntax error', results: [] }) });
  assert.equal((await compiler.evaluate(submission, tests)).compileError, 'syntax error');
});

test('languages come from the external runtime catalog', async () => {
  const rows = [{ id: 'java', name: 'Java', extension: '.java', mode: 'ONLINE_JUDGE' }];
  const adapter = new TestgenHttpJudge({ fetchImpl: async () => Response.json(rows) });
  assert.deepEqual(await adapter.languages(), rows);
});
