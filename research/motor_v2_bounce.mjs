// Batch, label-free adapter around the browser reducer.
import { createInterface } from 'node:readline';
import { BounceFilter, printableCode } from '../frontend/src/bounce.ts';

for await (const line of createInterface({ input: process.stdin })) {
  const { events, policies } = JSON.parse(line);
  const decisions = policies.map(({ threshold, keys }) => {
    const filter = new BounceFilter();
    const blocked = [];
    for (const [index, event] of events.entries()) {
      const { kind, key, code, ms, repeat } = event;
      if (kind === 'boundary') filter.clear();
      else if (kind === 'up' && code) filter.release(code, ms);
      else if (kind === 'down' && !repeat) {
        if (key.length === 1 && code && printableCode.test(code)) {
          if (filter.press(code, ms, keys[code] ?? threshold)) blocked.push(index);
        } else if (key !== 'Shift') filter.clear();
      }
    }
    return blocked;
  });
  process.stdout.write(JSON.stringify(decisions) + '\n');
}
