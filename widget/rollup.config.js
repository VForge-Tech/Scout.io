import resolve from '@rollup/plugin-node-resolve';
import commonjs from '@rollup/plugin-commonjs';
import typescript from '@rollup/plugin-typescript';
import terser from '@rollup/plugin-terser';
import peerDepsExternal from 'rollup-plugin-peer-deps-external';
import dts from 'rollup-plugin-dts';

const production = !process.env.ROLLUP_WATCH;

// React picks its production build by this variable, which browsers do not have.
const nodeEnv = {
  name: 'node-env',
  transform: (code) =>
    code.includes('process.env.NODE_ENV')
      ? { code: code.replaceAll('process.env.NODE_ENV', '"production"'), map: null }
      : null,
};

const build = [
  resolve({ browser: true }),
  commonjs(),
  typescript({ tsconfig: './tsconfig.json' }),
  production && terser(),
];

export default [
  {
    // For a <script> tag on any site: React is inside.
    input: 'src/index.ts',
    output: {
      file: 'dist/scout-widget.js',
      format: 'umd',
      name: 'ScoutWidget',
      sourcemap: true,
    },
    plugins: [nodeEnv, ...build],
  },
  {
    // For React applications: they bring their own.
    input: 'src/index.ts',
    output: { file: 'dist/scout-widget.esm.js', format: 'esm', sourcemap: true },
    plugins: [peerDepsExternal(), ...build],
  },
  {
    input: 'src/index.ts',
    output: [{ file: 'dist/index.d.ts', format: 'esm' }],
    plugins: [dts()],
  },
];
