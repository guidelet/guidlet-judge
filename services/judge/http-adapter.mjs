import { JudgePort } from './port.mjs';

/** HTTP adapter to the independently deployed TestcaseGenerator service. */
export class TestgenHttpJudge extends JudgePort {
  constructor({ baseUrl = process.env.TESTGEN_API_URL || 'http://127.0.0.1:8000',
    apiKey = process.env.TESTGEN_API_KEY || '', fetchImpl = fetch } = {}) {
    super();
    this.baseUrl = baseUrl.replace(/\/$/, '');
    this.apiKey = apiKey;
    this.fetch = fetchImpl;
  }

  async request(path, body) {
    const response = await this.fetch(`${this.baseUrl}/v1/judge${path}`, {
      method: body ? 'POST' : 'GET',
      headers: { 'content-type': 'application/json', ...(this.apiKey ? { 'X-API-Key': this.apiKey } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(body ? Math.max(900_000, 120_000 + body.tests.length * (body.timeLimitMs + 75_000)) : 10_000),
    });
    if (!response.ok) throw new Error(`Testcase service ${response.status}: ${(await response.text()).slice(0, 512)}`);
    return response.json();
  }

  async languages() {
    const rows = await this.request('/languages');
    if (!Array.isArray(rows) || rows.some(row => typeof row.id !== 'string' || typeof row.name !== 'string')) {
      throw new Error('Invalid Testcase service language catalog');
    }
    return rows;
  }

  async evaluate(submission, tests) {
    const payload = await this.request('/evaluate', {
      mode: 'ONLINE_JUDGE', language: submission.language, source: submission.source,
      timeLimitMs: submission.time_limit_ms, memoryLimitMb: submission.memory_limit_mb,
      checkerType: submission.checker_type.toUpperCase(),
      tests: tests.map(test => ({ id: test.id, input_text: test.input_text, expected_output: test.expected_output })),
    });
    if (payload.mode !== 'ONLINE_JUDGE' || (typeof payload.compileError !== 'string' &&
      (!Array.isArray(payload.results) || payload.results.length !== tests.length ||
       payload.results.some((row, index) => row.id !== tests[index].id ||
         !['AC', 'WA', 'RE', 'TLE'].includes(row.verdict) ||
         typeof row.stdout !== 'string' || typeof row.stderr !== 'string' ||
         !Number.isFinite(row.elapsedMs) || row.elapsedMs < 0)))) {
      throw new Error('Incomplete or invalid Testcase service results');
    }
    return payload;
  }
}
