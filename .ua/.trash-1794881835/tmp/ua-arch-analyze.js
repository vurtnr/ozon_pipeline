#!/usr/bin/env node
// Structural analysis for architecture layer identification.
// Usage: node ua-arch-analyze.js <input.json> <output.json>
const fs = require('fs');
const [, , inPath, outPath] = process.argv;
if (!inPath || !outPath) { console.error('usage: node ua-arch-analyze.js <input> <output>'); process.exit(1); }
try {
  const input = JSON.parse(fs.readFileSync(inPath, 'utf8'));
  const nodes = input.fileNodes || [];
  const importEdges = input.importEdges || [];
  const allEdges = input.allEdges || [];
  const byId = new Map(nodes.map(n => [n.id, n]));

  // A. Directory grouping (common prefix, then first segment)
  function commonDir(ps) {
    if (!ps.length) return '';
    const split = ps.map(p => p.split('/'));
    const first = split[0];
    const prefix = [];
    for (let i = 0; i < first.length - 1; i++) {
      if (split.every(s => s.length > i + 1 && s[i] === first[i])) prefix.push(first[i]); else break;
    }
    return prefix.length ? prefix.join('/') + '/' : '';
  }
  const prefix = commonDir(nodes.map(n => n.filePath));
  const groupOf = new Map();
  const directoryGroups = {};
  for (const n of nodes) {
    const rel = prefix && n.filePath.startsWith(prefix) ? n.filePath.slice(prefix.length) : n.filePath;
    const segs = rel.split('/');
    const g = segs.length > 1 ? segs[0] : 'root';
    groupOf.set(n.id, g);
    (directoryGroups[g] = directoryGroups[g] || []).push(n.id);
  }

  // B. Node type grouping
  const nodeTypeGroups = {};
  for (const n of nodes) (nodeTypeGroups[n.type] = nodeTypeGroups[n.type] || []).push(n.id);

  // C. Import adjacency: fan-in / fan-out
  const fanIn = {}, fanOut = {};
  for (const e of importEdges) {
    if (!byId.has(e.source) || !byId.has(e.target)) continue;
    fanOut[e.source] = (fanOut[e.source] || 0) + 1;
    fanIn[e.target] = (fanIn[e.target] || 0) + 1;
  }

  // D. Cross-category edges by node type
  const crossMap = new Map();
  for (const e of allEdges) {
    const s = byId.get(e.source), t = byId.get(e.target);
    if (!s || !t || s.type === t.type) continue;
    const k = `${s.type}|${t.type}|${e.type}`;
    crossMap.set(k, (crossMap.get(k) || 0) + 1);
  }
  const crossCategoryEdges = [...crossMap.entries()].map(([k, count]) => {
    const [fromType, toType, edgeType] = k.split('|');
    return { fromType, toType, edgeType, count };
  });

  // E. Inter-group import frequency
  const interMap = new Map();
  for (const e of importEdges) {
    const gs = groupOf.get(e.source), gt = groupOf.get(e.target);
    if (!gs || !gt || gs === gt) continue;
    const k = `${gs}|${gt}`;
    interMap.set(k, (interMap.get(k) || 0) + 1);
  }
  const interGroupImports = [...interMap.entries()].map(([k, count]) => {
    const [from, to] = k.split('|'); return { from, to, count };
  }).sort((a, b) => b.count - a.count);

  // F. Intra-group density
  const intraGroupDensity = {};
  for (const g of Object.keys(directoryGroups)) {
    let internal = 0, total = 0;
    for (const e of importEdges) {
      const gs = groupOf.get(e.source), gt = groupOf.get(e.target);
      if (gs === g || gt === g) {
        total++;
        if (gs === g && gt === g) internal++;
      }
    }
    intraGroupDensity[g] = { internalEdges: internal, totalEdges: total, density: total ? +(internal / total).toFixed(2) : 0 };
  }

  // G. Pattern matching (directory table + file-level)
  const dirPatterns = {
    routes: 'api', api: 'api', controllers: 'api', endpoints: 'api', handlers: 'api',
    services: 'service', core: 'service', lib: 'service', domain: 'service', logic: 'service',
    models: 'data', db: 'data', data: 'data', persistence: 'data', repository: 'data', entities: 'data',
    components: 'ui', views: 'ui', pages: 'ui', ui: 'ui', layouts: 'ui', screens: 'ui',
    middleware: 'middleware', plugins: 'middleware', interceptors: 'middleware', guards: 'middleware',
    utils: 'utility', helpers: 'utility', common: 'utility', shared: 'utility', tools: 'utility',
    config: 'config', constants: 'config', env: 'config', settings: 'config',
    __tests__: 'test', test: 'test', tests: 'test', spec: 'test', specs: 'test',
    types: 'types', interfaces: 'types', schemas: 'types', contracts: 'types', dtos: 'types',
    hooks: 'hooks', store: 'state', state: 'state', reducers: 'state', actions: 'state', slices: 'state',
    assets: 'assets', static: 'assets', public: 'assets', migrations: 'data',
    management: 'config', commands: 'config', templatetags: 'utility', signals: 'service',
    serializers: 'api', cmd: 'entry', internal: 'service', pkg: 'utility', routers: 'api',
    composables: 'service', blueprints: 'api', mailers: 'service', jobs: 'service', channels: 'service',
    bin: 'entry', docs: 'documentation', documentation: 'documentation', wiki: 'documentation',
    deploy: 'infrastructure', deployment: 'infrastructure', infra: 'infrastructure', infrastructure: 'infrastructure',
    '.github': 'ci-cd', '.gitlab': 'ci-cd', '.circleci': 'ci-cd',
    k8s: 'infrastructure', kubernetes: 'infrastructure', helm: 'infrastructure', charts: 'infrastructure',
    terraform: 'infrastructure', tf: 'infrastructure', docker: 'infrastructure',
    sql: 'data', database: 'data', schema: 'data'
  };
  const patternMatches = {};
  const filePatterns = {};
  for (const g of Object.keys(directoryGroups)) patternMatches[g] = dirPatterns[g] || null;
  for (const n of nodes) {
    const p = n.filePath;
    let label = null;
    if (/(\.test\.|\.spec\.|^test_.*\.py$|_test\.go$|Test\.java$|_spec\.rb$|Tests\.cs$)/.test(p) || /^tests\//.test(p)) label = 'test';
    else if (/\.d\.ts$/.test(p)) label = 'types';
    else if (/(^|\/)(index\.(ts|js)|__init__\.py)$/.test(p)) label = 'entry';
    else if (/(^|\/)(manage|wsgi|asgi)\.py$/.test(p)) label = p.endsWith('manage.py') ? 'entry' : 'config';
    else if (/(Cargo\.toml|go\.mod|Gemfile|pom\.xml|build\.gradle|composer\.json)$/.test(p)) label = 'config';
    else if (/(^|\/)(Dockerfile|docker-compose\..*)$/.test(p)) label = 'infrastructure';
    else if (/\.(tf|tfvars)$/.test(p)) label = 'infrastructure';
    else if (/\.github\/workflows\//.test(p) || /\.gitlab-ci\.yml$/.test(p) || /(^|\/)Jenkinsfile$/.test(p)) label = 'ci-cd';
    else if (/\.sql$/.test(p)) label = 'data';
    else if (/\.(graphql|gql|proto)$/.test(p)) label = 'types';
    else if (/\.(md|rst)$/.test(p)) label = 'documentation';
    else if (/(^|\/)Makefile$/.test(p)) label = 'infrastructure';
    if (label) filePatterns[n.id] = label;
  }

  // H. Deployment topology
  const infraFiles = nodes.map(n => n.filePath).filter(p =>
    /(^|\/)Dockerfile/.test(p) || /docker-compose/.test(p) || /\.tf$/.test(p) ||
    /k8s|kubernetes|helm/.test(p) || /\.github\/workflows\//.test(p) || /(^|\/)(Makefile|Jenkinsfile)$/.test(p));
  const deploymentTopology = {
    hasDockerfile: infraFiles.some(p => /Dockerfile/.test(p)),
    hasCompose: infraFiles.some(p => /docker-compose/.test(p)),
    hasK8s: infraFiles.some(p => /k8s|kubernetes|helm/.test(p)),
    hasTerraform: infraFiles.some(p => /\.tf$/.test(p)),
    hasCI: infraFiles.some(p => /workflows|gitlab-ci|Jenkinsfile/.test(p)),
    infraFiles
  };

  // I. Data pipeline detection
  const dataPipeline = {
    schemaFiles: nodes.filter(n => /\.(sql|graphql|proto)$/.test(n.filePath)).map(n => n.id),
    migrationFiles: nodes.filter(n => /migrations\//.test(n.filePath)).map(n => n.id),
    dataModelFiles: nodes.filter(n => /(^|\/)(models|entities)\//.test(n.filePath)).map(n => n.id),
    apiHandlerFiles: nodes.filter(n => /(^|\/)(routes|api|controllers|handlers)\//.test(n.filePath)).map(n => n.id)
  };

  // J. Documentation coverage per group
  const docByGroup = {};
  for (const n of nodes) {
    const g = groupOf.get(n.id);
    if (/\.(md|rst)$/.test(n.filePath)) docByGroup[g] = (docByGroup[g] || 0) + 1;
  }
  const groupNames = Object.keys(directoryGroups);
  const groupsWithDocs = groupNames.filter(g => docByGroup[g]);
  const docCoverage = {
    groupsWithDocs: groupsWithDocs.length,
    totalGroups: groupNames.length,
    coverageRatio: +(groupsWithDocs.length / groupNames.length).toFixed(2),
    undocumentedGroups: groupNames.filter(g => !docByGroup[g])
  };

  // K. Dependency direction between groups
  const dirDep = new Map();
  for (const { from, to, count } of interGroupImports) {
    const k = [from, to].sort().join('|');
    const rec = dirDep.get(k) || { a: [from, to].sort()[0], fwd: 0, rev: 0 };
    if (from === rec.a) rec.fwd += count; else rec.rev += count;
    dirDep.set(k, rec);
  }
  const dependencyDirection = [];
  for (const rec of dirDep.values()) {
    const b = rec.a === interMap ? null : null; // placeholder
  }
  const dependencyDirectionOut = [];
  for (const [k, rec] of dirDep.entries()) {
    const [a, b] = k.split('|');
    if (rec.fwd > rec.rev) dependencyDirectionOut.push({ dependent: a, dependsOn: b, weight: rec.fwd - rec.rev });
    else if (rec.rev > rec.fwd) dependencyDirectionOut.push({ dependent: b, dependsOn: a, weight: rec.rev - rec.fwd });
  }
  dependencyDirectionOut.sort((x, y) => y.weight - x.weight);

  // Stats
  const filesPerGroup = {};
  for (const [g, ids] of Object.entries(directoryGroups)) filesPerGroup[g] = ids.length;
  const nodeTypeCounts = {};
  for (const [t, ids] of Object.entries(nodeTypeGroups)) nodeTypeCounts[t] = ids.length;

  const topFanIn = Object.fromEntries(Object.entries(fanIn).sort((a, b) => b[1] - a[1]).slice(0, 15));
  const topFanOut = Object.fromEntries(Object.entries(fanOut).sort((a, b) => b[1] - a[1]).slice(0, 15));

  const result = {
    scriptCompleted: true,
    commonPrefix: prefix,
    directoryGroups,
    nodeTypeGroups,
    crossCategoryEdges,
    interGroupImports,
    intraGroupDensity,
    patternMatches,
    filePatternMatches: filePatterns,
    deploymentTopology,
    dataPipeline,
    docCoverage,
    dependencyDirection: dependencyDirectionOut,
    fileStats: { totalFileNodes: nodes.length, filesPerGroup, nodeTypeCounts },
    fileFanIn: topFanIn,
    fileFanOut: topFanOut
  };
  fs.writeFileSync(outPath, JSON.stringify(result, null, 2));
  console.log(`OK: ${nodes.length} nodes, ${groupNames.length} groups -> ${outPath}`);
} catch (err) {
  console.error(err.stack || String(err));
  process.exit(1);
}
