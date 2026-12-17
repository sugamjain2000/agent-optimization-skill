import { expect, test } from 'vitest';
import { mountUim } from '../src/uim/index.js';

test('the optional UIM entry can be imported without browser globals', () => {
  expect(typeof window).toBe('undefined');
  expect(typeof document).toBe('undefined');
  expect(typeof mountUim).toBe('function');
});
