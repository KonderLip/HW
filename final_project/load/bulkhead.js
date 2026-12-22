import http from 'k6/http';
import exec from 'k6/execution';
import {SharedArray} from 'k6/data';
import {Counter, Rate, Trend} from 'k6/metrics';

const base = __ENV.BASE_URL || 'http://127.0.0.1:8000';
const items = new SharedArray('items', () => JSON.parse(open('./items.json')));
const rate = Number(__ENV.RATE || 850);
const peak = __ENV.DURATION || '30s';
const success = new Trend('peak_success_ms', true);
const errors = new Rate('peak_errors');
const rejected = new Counter('peak_rejected');
const requests = new Counter('peak_requests');
const recovered = new Rate('recovery_ok');
const after = new Trend('recovery_ms', true);

const thresholds = {'dropped_iterations': ['count==0']};
for (let i = 0; i < 10; i++) {
    thresholds[`recovery_ok{second:${i}}`] = ['rate==1'];
}

export const options = {
    scenarios: {
        peak: {
            executor: 'constant-arrival-rate', rate, duration: peak,
            preAllocatedVUs: rate, maxVUs: rate * 2,
        },
        recovery: {
            executor: 'constant-arrival-rate', rate: 40, duration: '10s',
            startTime: peak, preAllocatedVUs: 40, maxVUs: 200,
        },
    },
    thresholds,
    summaryTrendStats: ['p(50)', 'p(95)', 'p(99)', 'max'],
};

export default function () {
    const second = Math.floor((Date.now() - exec.scenario.startTime) / 1000);
    const id = items[Math.floor(Math.random() * items.length)];
    const res = http.post(
        base + '/simple_predict',
        JSON.stringify({item_id: id}),
        {headers: {'Content-Type': 'application/json'}, timeout: '10s'},
    );
    if (exec.scenario.name === 'recovery') {
        const ok = res.status === 200 && res.timings.duration <= 400;
        recovered.add(ok, {second: String(second)});
        after.add(res.timings.duration);
        return;
    }
    requests.add(1);
    errors.add(res.status !== 200);
    rejected.add(res.status === 503 && res.headers['Retry-After'] ? 1 : 0);
    if (res.status === 200) {
        success.add(res.timings.duration);
    }
}
