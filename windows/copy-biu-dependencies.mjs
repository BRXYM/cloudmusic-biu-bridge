import { cpSync, existsSync, readFileSync } from 'node:fs';
import { isBuiltin } from 'node:module';
import { basename, dirname, join, relative, resolve } from 'node:path';

const [entry, modulesRoot, output] = process.argv.slice(2).map(value => resolve(value));
const workspace = dirname(modulesRoot);
const visited = new Set();

function findPackage(name, from) {
  for (let directory = from; ; directory = dirname(directory)) {
    const packageDir = join(directory, 'node_modules', name);
    if (existsSync(join(packageDir, 'package.json'))) return packageDir;
    if (directory === workspace) return undefined;
  }
}

function copyPackage(name, from, required = true) {
  if (name === 'electron' || isBuiltin(name)) return;
  const packageDir = findPackage(name, from);
  if (!packageDir) {
    if (required) throw new Error(`Missing Biu dependency: ${name}`);
    return;
  }
  if (visited.has(packageDir)) return;
  visited.add(packageDir);
  cpSync(packageDir, join(output, relative(modulesRoot, packageDir)), {
    recursive: true,
    filter: path => basename(path) !== 'node_modules',
  });
  const metadata = JSON.parse(readFileSync(join(packageDir, 'package.json'), 'utf8'));
  const optional = { ...metadata.peerDependencies, ...metadata.optionalDependencies };
  for (const dependency of Object.keys(metadata.dependencies ?? {})) {
    copyPackage(dependency, packageDir, !Object.hasOwn(optional, dependency));
  }
  for (const dependency of Object.keys(optional)) copyPackage(dependency, packageDir, false);
}

const main = readFileSync(entry, 'utf8');
for (const [, name] of main.matchAll(/^import\s+[^;]*?\sfrom\s+['"]([^'"]+)['"];?/gm)) {
  if (name.startsWith('.') || isBuiltin(name)) continue;
  const segments = name.split('/');
  copyPackage(segments.slice(0, name.startsWith('@') ? 2 : 1).join('/'), workspace);
}
if (!visited.size) throw new Error('No Biu runtime dependencies were copied');
console.log(`Copied ${visited.size} Biu runtime packages`);
