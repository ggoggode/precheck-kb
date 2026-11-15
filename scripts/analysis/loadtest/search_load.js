// k6 load test of POST /search: queries sampled from the QA-100 set; every second request carries one of the 7 dev slot sets.
import http from 'k6/http';
import { check } from 'k6';
import { SharedArray } from 'k6/data';

const data = JSON.parse(open('./payload.json'));
const queries = new SharedArray('q', () => data.queries);
const slots = new SharedArray('s', () => data.slots);
const VUS = Number(__ENV.VUS || 1);
const BASE = __ENV.BASE || 'http://127.0.0.1:8765';

export const options = {
  scenarios: { load: { executor: 'constant-vus', vus: VUS, duration: __ENV.DURATION || '30s', gracefulStop: '10s' } },
  summaryTrendStats: ['min', 'med', 'p(95)', 'p(99)', 'max', 'avg'],
};

export default function () {
  const n = __ITER * VUS + (__VU - 1);
  const body = { query: queries[n % queries.length], top_k_per_source: 3 };
  if (n % 2 === 1) body.slots = slots[n % slots.length];
  const res = http.post(`${BASE}/search`, JSON.stringify(body), { headers: { 'Content-Type': 'application/json' }, timeout: '60s' });
  check(res, { 'status 200': (r) => r.status === 200, 'has evidences': (r) => r.status === 200 && r.json('evidences').length > 0 });
}

export function handleSummary(d) {
  const m = d.metrics;
  const out = {
    vus: VUS, duration: __ENV.DURATION || '30s',
    requests: m.http_reqs.values.count, rps: m.http_reqs.values.rate,
    failed_rate: m.http_req_failed ? m.http_req_failed.values.rate : null,
    checks_pass_rate: m.checks ? m.checks.values.rate : null,
    latency_ms: m.http_req_duration.values,
    iterations: m.iterations.values.count,
  };
  return { stdout: JSON.stringify(out) + '\n', [`k6_vus${VUS}.json`]: JSON.stringify(out, null, 1) };
}
