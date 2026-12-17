import js from '@eslint/js';
import globals from 'globals';
import tseslint from 'typescript-eslint';

// The uim/ adapter must never import the kit reducer or projection layer:
// the module owns state through Google's connector (spec invariant 3).
export default tseslint.config(
  { ignores: ['dist/', 'node_modules/', 'testing/'] },
  js.configs.recommended,
  {
    files: ['src/**/*.ts', 'src/**/*.tsx'],
    languageOptions: { parser: tseslint.parser, globals: globals.browser },
    rules: {
      // tsc's noUnusedLocals/noUnusedParameters already cover this; the base
      // rule cannot read type positions.
      'no-unused-vars': 'off',
      // tsc reports undefined identifiers itself; the base rule cannot see
      // lib types used in type positions (EventSourceInit, RequestInit).
      'no-undef': 'off',
    },
  },
  {
    files: ['src/uim/**/*.ts'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['../core/*', '../core/**', '**/core/*', '**/core/**'],
              message:
                'uim/ must not import the kit reducer or projection layer; the Google connector owns module state.',
            },
          ],
        },
      ],
    },
  }
);
