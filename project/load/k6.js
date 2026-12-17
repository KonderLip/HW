import http from 'k6/http';
import {check} from 'k6';
import {SharedArray} from 'k6/data';
import {Rate} from 'k6/metrics';

const base = __ENV.BASE_URL || 'http://127.0.0.1:8000';
const rate = Number(__ENV.RATE || 50);
const items = new SharedArray('items', () => JSON.parse(open('./items.json')));
const available = new Rate('available');
const fast = new Rate('within_400ms');

export const options = {
    scenarios: {
        predict: {
            executor: 'constant-arrival-rate',
            rate,
            timeUnit: '1s',
            duration: __ENV.DURATION || '1m',
            preAllocatedVUs: Math.max(25, Math.ceil(rate * 0.4)),
            maxVUs: Math.max(100, rate),
        },
    },
    thresholds: {
        available: ['rate>=0.995'],
        within_400ms: ['rate>=0.99'],
        checks: ['rate==1'],
        dropped_iterations: ['count==0'],
    },
    summaryTrendStats: ['p(50)', 'p(95)', 'p(99)', 'max'],
};

export default function () {
    const id = items[Math.floor(Math.random() * items.length)];
    const res = http.post(
        base + '/simple_predict',
        JSON.stringify({item_id: id}),
        {headers: {'Content-Type': 'application/json'}, timeout: '10s'},
    );
    available.add(res.status > 0 && res.status < 500);
    fast.add(res.status > 0 && res.timings.duration <= 400);
    check(res, {'no client or transport error': r => r.status === 200 || r.status >= 500});
}
