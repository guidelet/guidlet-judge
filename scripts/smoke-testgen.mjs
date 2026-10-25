import assert from 'node:assert/strict';
import {judgeWithTestgen} from '../services/judge/testgen.mjs';
const tests = [{id:'one',input_text:'1 2\n',expected_output:'3\n'}];
for (const [language,source,want] of [
  ['cpp20','#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b;}', 'AC'],
  ['python3','print(sum(map(int,input().split())))', 'AC'],
  ['python3','print(0)', 'WA'],
  ['cpp20','not c++', 'CE'],
  ['python3','while True: pass', 'TLE'],
  ['python3','raise RuntimeError("smoke")', 'RE'],
]) {
  const result = await judgeWithTestgen({language, source, time_limit_ms:1000, memory_limit_mb:256, checker_type:'token'}, tests);
  const got = typeof result.compileError === 'string' ? 'CE' : result.results[0]?.verdict;
  console.log(JSON.stringify({language,want,got,backend:result.backend}));
  assert.equal(got,want);
}
