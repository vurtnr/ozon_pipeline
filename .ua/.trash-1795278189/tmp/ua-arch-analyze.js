#!/usr/bin/env node
const fs = require('fs');

function main() {
  const inputPath = process.argv[2];
  const outputPath = process.argv[3];
  if (!inputPath || !outputPath) {
    console.error('Usage: node ua-arch-analyze.js <input.json> <output.json>');
    process.exit(1);
  }
  const data = JSON.parse(fs.readFileSync(inputPath, 'utf8'));
  const fileNodes = data.fileNodes || [];
  const importEdges = data.importEdges || [];
  const allEdges = data.allEdges || [];

  const nodeById = new Map();
  for (const n of fileNodes) nodeById.set(n.id, n);

  // ---- A. Directory grouping (common prefix removal, then first segment) ----
  const paths = fileNodes.map(n => n.filePath || n.id.replace(/^\w+:/, ''));
  function commonPrefixDir(ps) {
    if (ps.length === 0) return '';
    let prefix = ps[0].split('/').slice(0, -1);
    for (const p of ps) {
      const segs = p.split('/').slice(0, -1);
      let i = 0;
      while (i < prefix.length && i < segs.length && prefix[i] === segs[i]) i++;
      prefix = prefix.slice(0, i);
      if (prefix.length === 0) break;
    }
    return prefix.length ? prefix.join('/') + '/' : '';
  }
  const prefix = commonPrefixDir(paths);
  const directoryGroups = {};
  const groupOf = new Map();
  for (const n of fileNodes) {
    const p = n.filePath || '';
    let rel = p.startsWith(prefix) ? p.slice(prefix.length) : p;
    const segs = rel.split('/');
    let group;
    if (segs.length === 1) group = '(root)';
    else group = segs[0];
    (directoryGroups[group] = directoryGroups[group] || []).push(n.id);
    groupOf.set(n.id, group);
  }

  // ---- B. Node type grouping ----
  const nodeTypeGroups = {};
  for (const n of fileNodes) {
    (nodeTypeGroups[n.type] = nodeTypeGroups[n.type] || []).push(n.id);
  }

  // ---- C. Import adjacency, fan-in / fan-out ----
  const fileFanIn = {};
  const fileFanOut = {};
  for (const e of importEdges) {
    fileFanOut[e.source] = (fileFanOut[e.source] || 0) + 1;
    fileFanIn[e.target] = (fileFanIn[e.target] || 0) + 1;
  }

  // ---- D. Cross-category dependency analysis (allEdges) ----
  const crossMap = new Map();
  for (const e of allEdges) {
    const s = nodeById.get(e.source);
    const t = nodeById.get(e.target);
    if (!s || !t) continue;
    if (s.type === t.type) continue; // cross-category only
    const key = `${s.type}|${t.type}|${e.type}`;
    crossMap.set(key, (crossMap.get(key) || 0) + 1);
  }
  const crossCategoryEdges = [...crossMap.entries()].map(([k, count]) => {
    const [fromType, toType, edgeType] = k.split('|');
    return { fromType, toType, edgeType, count };
  }).sort((a, b) => b.count - a.count);

  // ---- E. Inter-group import frequency ----
  const interMap = new Map();
  const intraStats = {};
  for (const g of Object.keys(directoryGroups)) intraStats[g] = { internalEdges: 0, totalEdges: 0 };
  for (const e of importEdges) {
    const gs = groupOf.get(e.source);
    const gt = groupOf.get(e.target);
    if (!gs || !gt) continue;
    intraStats[gs].totalEdges++;
    if (gs !== gt) intraStats[gt].totalEdges++;
    if (gs === gt) intraStats[gs].internalEdges++;
    else {
      const key = `${gs}|${gt}`;
      interMap.set(key, (interMap.get(key) || 0) + 1);
    }
  }
  const interGroupImports = [...interMap.entries()].map(([k, count]) => {
    const [from, to] = k.split('|');
    return { from, to, count };
  }).sort((a, b) => b.count - a.count);

  const intraGroupDensity = {};
  for (const [g, s] of Object.entries(intraStats)) {
    intraGroupDensity[g] = {
      internalEdges: s.internalEdges,
      totalEdges: s.totalEdges,
      density: s.totalEdges > 0 ? +(s.internalEdges / s.totalEdges).toFixed(3) : 0,
    };
  }

  // ---- G. Directory pattern matching ----
  const dirPatterns = [
    [/^(routes|api|controllers|endpoints|handlers|serializers|controller|routers|blueprints)$/, 'api'],
    [/^(services|core|lib|domain|logic|internal|signals|mailers|jobs|channels|composables)$/, 'service'],
    [/^(models|db|data|persistence|repository|entities|entity|migrations|sql|database|schema)$/, 'data'],
    [/^(components|views|pages|ui|layouts|screens)$/, 'ui'],
    [/^(middleware|plugins|interceptors|guards)$/, 'middleware'],
    [/^(utils|helpers|common|shared|tools|templatetags|pkg)$/, 'utility'],
    [/^(config|constants|env|settings|management|commands)$/, 'config'],
    [/^(__tests__|test|tests|spec|specs)$/, 'test'],
    [/^(types|interfaces|schemas|contracts|dtos|dto|request|response)$/, 'types'],
    [/^hooks$/, 'hooks'],
    [/^(store|state|reducers|actions|slices)$/, 'state'],
    [/^(assets|static|public)$/, 'assets'],
    [/^(cmd|bin)$/, 'entry'],
    [/^(docs|documentation|wiki)$/, 'documentation'],
    [/^(deploy|deployment|infra|infrastructure|k8s|kubernetes|helm|charts|terraform|tf|docker)$/, 'infrastructure'],
    [/^(\.github|\.gitlab|\.circleci)$/, 'ci-cd'],
  ];
  const patternMatches = {};
  for (const g of Object.keys(directoryGroups)) {
    let label = null;
    for (const [re, lbl] of dirPatterns) {
      if (re.test(g)) { label = lbl; break; }
    }
    if (!label) {
      // file-level patterns for flat groups
      const files = directoryGroups[g];
      if (files.every(id => /(^|\/)(test_[^/]*\.py|[^/]*_test\.go|[^/]*\.test\.[^/]+|[^/]*\.spec\.[^/]+)$/.test(id))) label = 'test';
      else if (files.every(id => /\.(md|rst)$/.test(id))) label = 'documentation';
      else if (files.every(id => /\.(json|ya?ml|toml|ini|cfg)$/.test(id))) label = 'config';
    }
    patternMatches[g] = label;
  }

  // ---- H. Deployment topology ----
  const allPaths = paths;
  const hasDockerfile = allPaths.some(p => /(^|\/)Dockerfile[^/]*$/.test(p));
  const hasCompose = allPaths.some(p => /docker-compose\.[^/]*\.ya?ml$|docker-compose\.ya?ml$/.test(p));
  const hasK8s = allPaths.some(p => /k8s|kubernetes|helm/.test(p));
  const hasTerraform = allPaths.some(p => /\.tf$/.test(p));
  const hasCI = allPaths.some(p => /\.github\/workflows\//.test(p) || /\.gitlab-ci\.yml$/.test(p) || /Jenkinsfile$/.test(p));
  const infraFiles = allPaths.filter(p => hasDockerfile && /Dockerfile/.test(p) || hasCompose && /docker-compose/.test(p) || hasCI && /\.github\/workflows\/|\.gitlab-ci|Jenkinsfile/.test(p));

  // ---- I. Data pipeline ----
  const schemaFiles = allPaths.filter(p => /\.(sql|graphql|gql|proto|prisma)$/.test(p));
  const migrationFiles = allPaths.filter(p => /migration/i.test(p));
  const dataModelFiles = allPaths.filter(p => /(^|\/)(models|entities|schema)\//.test(p));
  const apiHandlerFiles = allPaths.filter(p => /(^|\/)(routes|api|controllers|handlers|endpoints)\//.test(p));

  // ---- J. Documentation coverage ----
  const groupsWithDocs = Object.keys(directoryGroups).filter(g =>
    directoryGroups[g].some(id => /\.(md|rst)$/.test(id))
  );
  const docCoverage = {
    groupsWithDocs: groupsWithDocs.length,
    totalGroups: Object.keys(directoryGroups).length,
    coverageRatio: +(groupsWithDocs.length / Object.keys(directoryGroups).length).toFixed(2),
    undocumentedGroups: Object.keys(directoryGroups).filter(g => !groupsWithDocs.includes(g)),
  };

  // ---- K. Dependency direction ----
  const dirPair = new Map();
  for (const { from, to, count } of interGroupImports) {
    const key = [from, to].sort().join('|');
    dirPair.set(key, dirPair.get(key) || {});
    dirPair.get(key)[`${from}->${to}`] = count;
  }
  const dependencyDirection = [];
  for (const [key, directions] of dirPair.entries()) {
    const keys = Object.keys(directions);
    if (keys.length === 1) {
      const [d] = keys[0].split('->');
      const [, tgt] = keys[0].split('->');
      dependencyDirection.push({ dependent: d, dependsOn: tgt });
    } else {
      const [a, b] = key.split('|');
      const ab = directions[`${a}->${b}`] || 0;
      const ba = directions[`${b}->${a}`] || 0;
      if (ab >= ba) dependencyDirection.push({ dependent: a, dependsOn: b });
      else dependencyDirection.push({ dependent: b, dependsOn: a });
    }
  }

  const filesPerGroup = {};
  for (const [g, ids] of Object.entries(directoryGroups)) filesPerGroup[g] = ids.length;
  const nodeTypeCounts = {};
  for (const [t, ids] of Object.entries(nodeTypeGroups)) nodeTypeCounts[t] = ids.length;

  const out = {
    scriptCompleted: true,
    commonPrefix: prefix,
    directoryGroups,
    nodeTypeGroups,
    crossCategoryEdges,
    interGroupImports,
    intraGroupDensity,
    patternMatches,
    deploymentTopology: { hasDockerfile, hasCompose, hasK8s, hasTerraform, hasCI, infraFiles },
    dataPipeline: { schemaFiles, migrationFiles, dataModelFiles, apiHandlerFiles },
    docCoverage,
    dependencyDirection,
    fileStats: { totalFileNodes: fileNodes.length, filesPerGroup, nodeTypeCounts },
    fileFanIn: Object.fromEntries(Object.entries(fileFanIn).sort((a, b) => b[1] - a[1])),
    fileFanOut: Object.fromEntries(Object.entries(fileFanOut).sort((a, b) => b[1] - a[1])),
  };
  fs.writeFileSync(outputPath, JSON.stringify(out, null, 2));
  console.log(`OK: analyzed ${fileNodes.length} file nodes, ${importEdges.length} import edges, ${allEdges.length} total edges -> ${outputPath}`);
}

try { main(); } catch (err) { console.error(err && err.stack || err); process.exit(1); }
