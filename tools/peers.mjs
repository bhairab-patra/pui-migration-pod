// stdin: {"app": {name: range}, "peers": {name: range}}  stdout: compatibility rows
import fs from 'node:fs';
import semver from 'semver';

const { app, peers } = JSON.parse(fs.readFileSync(0, 'utf8'));
const rows = Object.entries(peers).map(([name, required]) => {
  const declared = app[name] ?? null;
  let status = 'missing';
  if (declared) {
    const min = semver.validRange(declared) ? semver.minVersion(declared) : null;
    status = !min ? 'unknown' : semver.satisfies(min, required) ? 'ok' : 'incompatible';
  }
  return { package: name, required, declared, status };
});
console.log(JSON.stringify(rows));
