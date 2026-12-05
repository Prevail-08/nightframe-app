import {defineConfig} from 'vite';
import {readFileSync} from 'node:fs';

function designTokens() {
    return {
        name: 'nightframe-design-tokens',
        generateBundle() {
            const definitions = JSON.parse(readFileSync(new URL('../shared/tokens.json', import.meta.url), 'utf8'));
            const declarations = Object.entries(definitions).flatMap(([group, values]) =>
                Object.entries(values).map(([name, value]) => {
                    const unit = typeof value === 'number' && group !== 'font' ? 'px' : '';
                    return '    --nf-' + group + '-' + name + ': ' + value + unit + ';';
                }));
            this.emitFile({type: 'asset', fileName: 'tokens.css',
                source: ':root {\n' + declarations.join('\n') + '\n}\n'});
        },
    };
}

export default defineConfig({
    envDir: false,
    plugins: [designTokens()],
    define: {'process.env.NODE_ENV': JSON.stringify('production')},
    build: {
        target: 'es2022',
        minify: 'esbuild',
        rollupOptions: {
            input: 'src/home.tsx',
            preserveEntrySignatures: 'strict',
            output: {entryFileNames: 'cinema.js'},
        },
    },
});

