#!/usr/bin/env node
'use strict';

const fs = require('fs');

function main() {
  const inputPath = process.argv[2];
  const outputPath = process.argv[3];
  if (!inputPath || !outputPath) {
    console.error('Usage: ua-tour-analyze.js <input.json> <output.json>');
    process.exit(1);
  }

  const input = JSON.parse(fs.readFileSync(inputPath, 'utf8'));
  const { nodes, edges, layers } = input;

  const nodeById = new Map();
  for (const n of nodes) nodeById.set(n.id, n);

  // A/B. Fan-in / fan-out (count only edges between known nodes)
  const fanIn = new Map();
  const fanOut = new Map();
  for (const id of nodeById.keys()) { fanIn.set(id, 0); fanOut.set(id, 0); }
  const validEdges = [];
  for (const e of edges) {
    if (!nodeById.has(e.source) || !nodeById.has(e.target)) continue;
    validEdges.push(e);
    fanOut.set(e.source, fanOut.get(e.source) + 1);
    fanIn.set(e.target, fanIn.get(e.target) + 1);
  }

  const fanInRanking = [...fanIn.entries()]
    .map(([id, v]) => ({ id, fanIn: v, name: nodeById.get(id).name }))
    .sort((a, b) => b.fanIn - a.fanIn || a.id.localeCompare(b.id))
    .slice(0, 20);

  const fanOutRanking = [...fanOut.entries()]
    .map(([id, v]) => ({ id, fanOut: v, name: nodeById.get(id).name }))
    .sort((a, b) => b.fanOut - a.fanOut || a.id.localeCompare(b.id))
    .slice(0, 20);

  // C. Entry point candidates
  const fanOutThresholdTop10 = (() => {
    const vals = [...fanOut.values()].sort((a, b) => b - a);
    return vals[Math.max(0, Math.floor(vals.length * 0.1) - 1)] ?? 0;
  })();
  const fanInThresholdBottom25 = (() => {
    const vals = [...fanIn.values()].sort((a, b) => a - b);
    return vals[Math.min(vals.length - 1, Math.floor(vals.length * 0.25))] ?? 0;
  })();

  const entryNames = new Set([
    'index.ts', 'index.js', 'main.ts', 'main.js', 'app.ts', 'app.js',
    'server.ts', 'server.js', 'mod.rs', 'main.go', 'main.py', 'main.rs',
    'manage.py', 'app.py', 'wsgi.py', 'asgi.py', 'run.py', '__main__.py',
    'Application.java', 'Main.java', 'Program.cs', 'config.ru', 'index.php',
    'App.swift', 'Application.kt', 'main.cpp', 'main.c'
  ]);
  const codeTypes = new Set(['file']);

  const candidates = [];
  for (const n of nodes) {
    let score = 0;
    const fp = n.filePath || '';
    const depth = fp.split('/').length; // 1 = root
    if (codeTypes.has(n.type)) {
      if (entryNames.has(n.name)) score += 3;
      if (depth <= 2) score += 1;
      if (fanOut.get(n.id) >= fanOutThresholdTop10 && fanOut.get(n.id) > 0) score += 1;
      if (fanIn.get(n.id) <= fanInThresholdBottom25) score += 1;
    } else if (n.type === 'document') {
      if (n.name === 'README.md' && depth === 1) score += 5;
      else if (n.name.endsWith('.md') && depth === 1) score += 2;
    }
    if (score > 0) {
      candidates.push({ id: n.id, score, name: n.name, summary: n.summary || '' });
    }
  }
  candidates.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
  const entryPointCandidates = candidates.slice(0, 5);

  // D. BFS from top CODE entry point (imports + calls, forward)
  const adj = new Map();
  for (const e of validEdges) {
    if (e.type !== 'imports' && e.type !== 'calls') continue;
    if (!adj.has(e.source)) adj.set(e.source, []);
    adj.get(e.source).push(e.target);
  }
  const codeEntry = candidates.find(c => codeTypes.has(nodeById.get(c.id).type));
  const bfsTraversal = { startNode: null, order: [], depthMap: {}, byDepth: {} };
  if (codeEntry) {
    const start = codeEntry.id;
    bfsTraversal.startNode = start;
    const visited = new Set([start]);
    let frontier = [start];
    let depth = 0;
    while (frontier.length) {
      const level = [];
      const next = [];
      for (const id of frontier) {
        visited.add(id);
        level.push(id);
        bfsTraversal.depthMap[id] = depth;
        bfsTraversal.order.push(id);
        for (const t of adj.get(id) || []) {
          if (!visited.has(t)) { visited.add(t); next.push(t); }
        }
      }
      bfsTraversal.byDepth[String(depth)] = level;
      frontier = next;
      depth++;
      if (depth > 30) break;
    }
  }

  // E. Non-code file inventory
  const nonCodeFiles = { documentation: [], infrastructure: [], data: [], config: [] };
  const docTypes = new Set(['document']);
  const infraTypes = new Set(['service', 'pipeline', 'resource']);
  const dataTypes = new Set(['table', 'schema', 'endpoint']);
  const configTypes = new Set(['config']);
  for (const n of nodes) {
    const entry = { id: n.id, name: n.name, type: n.type, summary: n.summary || '' };
    if (docTypes.has(n.type)) nonCodeFiles.documentation.push(entry);
    else if (infraTypes.has(n.type)) nonCodeFiles.infrastructure.push(entry);
    else if (dataTypes.has(n.type)) nonCodeFiles.data.push(entry);
    else if (configTypes.has(n.type)) nonCodeFiles.config.push(entry);
  }

  // F. Tightly coupled clusters (mutual imports/calls pairs, expanded by 2+ connections)
  const pairKey = (a, b) => (a < b ? a + '\u0000' + b : b + '\u0000' + a);
  const dirEdges = new Map(); // pairKey -> Set of directions
  const neighborEdges = new Map(); // id -> Map(neighbor -> edgeCount) for imports/calls
  for (const e of validEdges) {
    if (e.type !== 'imports' && e.type !== 'calls') continue;
    const k = pairKey(e.source, e.target);
    if (!dirEdges.has(k)) dirEdges.set(k, new Set());
    dirEdges.get(k).add(e.source + '>' + e.target);
    if (!neighborEdges.has(e.source)) neighborEdges.set(e.source, new Map());
    const m = neighborEdges.get(e.source);
    m.set(e.target, (m.get(e.target) || 0) + 1);
  }
  const seedPairs = [];
  const seenPair = new Set();
  for (const [k, dirs] of dirEdges.entries()) {
    const [a, b] = k.split('\u0000');
    if (dirs.size >= 2 && !seenPair.has(k)) {
      seenPair.add(k);
      seedPairs.push([a, b]);
    }
  }
  // union-find over seed pairs
  const parent = new Map();
  const find = x => { while (parent.get(x) !== x) parent.set(x, parent.get(parent.get(x))); return parent.get(x); };
  const union = (a, b) => { parent.set(find(a), find(b)); };
  for (const n of nodes) parent.set(n.id, n.id);
  for (const [a, b] of seedPairs) union(a, b);
  const groups = new Map();
  for (const n of nodes) {
    const r = find(n.id);
    if (!groups.has(r)) groups.set(r, []);
    groups.get(r).push(n.id);
  }
  const clusters = [];
  for (const members of groups.values()) {
    const set = new Set(members);
    let edgeCount = 0;
    for (const e of validEdges) {
      if ((e.type === 'imports' || e.type === 'calls') && set.has(e.source) && set.has(e.target)) edgeCount++;
    }
    if (members.length >= 2 && members.length <= 5 && edgeCount >= 2) {
      clusters.push({ nodes: members, edgeCount });
    }
  }
  clusters.sort((a, b) => b.edgeCount - a.edgeCount || b.nodes.length - a.nodes.length);
  const topClusters = clusters.slice(0, 10);

  // G. Layers
  const layersOut = { count: layers.length, list: layers.map(l => ({ id: l.id, name: l.name, description: l.description || '' })) };

  // H. Node summary index
  const nodeSummaryIndex = {};
  for (const n of nodes) {
    nodeSummaryIndex[n.id] = { name: n.name, type: n.type, summary: n.summary || '' };
  }

  const result = {
    scriptCompleted: true,
    entryPointCandidates,
    fanInRanking,
    fanOutRanking,
    bfsTraversal,
    nonCodeFiles,
    clusters: topClusters,
    layers: layersOut,
    nodeSummaryIndex,
    totalNodes: nodes.length,
    totalEdges: edges.length
  };

  fs.writeFileSync(outputPath, JSON.stringify(result, null, 2));
  console.log('OK nodes=' + nodes.length + ' edges=' + edges.length +
    ' entryCandidates=' + entryPointCandidates.length +
    ' bfsReached=' + bfsTraversal.order.length +
    ' clusters=' + topClusters.length);
}

try {
  main();
} catch (err) {
  console.error('FATAL: ' + (err && err.stack || err));
  process.exit(1);
}
