#!/usr/bin/env node
const fs = require('fs');
try {
  const [,, inPath, outPath] = process.argv;
  const g = JSON.parse(fs.readFileSync(inPath, 'utf8'));
  const { nodes, edges, layers } = g;
  const nodeById = new Map(nodes.map(n => [n.id, n]));
  const fanIn = new Map(), fanOut = new Map();
  for (const n of nodes) { fanIn.set(n.id, 0); fanOut.set(n.id, 0); }
  for (const e of edges) {
    if (fanOut.has(e.source)) fanOut.set(e.source, fanOut.get(e.source) + 1);
    if (fanIn.has(e.target)) fanIn.set(e.target, fanIn.get(e.target) + 1);
  }
  const top = (m, k, n=20) => [...m.entries()].map(([id,v])=>({id,[k]:v,name:nodeById.get(id)?.name})).sort((a,b)=>b[k]-a[k]).slice(0,n);
  const fanInRanking = top(fanIn, 'fanIn');
  const fanOutRanking = top(fanOut, 'fanOut');
  const fanOutThreshold = [...fanOut.values()].sort((a,b)=>b-a)[Math.floor(nodes.length*0.1)] ?? 0;
  const fanInVals = [...fanIn.values()].sort((a,b)=>a-b);
  const fanInThreshold = fanInVals[Math.floor(nodes.length*0.25)] ?? 0;
  const entryNames = new Set(['index.ts','index.js','main.ts','main.js','app.ts','app.js','server.ts','server.js','mod.rs','main.go','main.py','main.rs','manage.py','app.py','wsgi.py','asgi.py','run.py','__main__.py','Application.java','Main.java','Program.cs','config.ru','index.php','App.swift','Application.kt','main.cpp','main.c']);
  const scored = [];
  for (const n of nodes) {
    let s = 0;
    const depth = (n.filePath||'').split('/').length - 1;
    if (n.type === 'file') {
      if (entryNames.has(n.name)) s += 3;
      if (depth <= 1) s += 1;
      if ((fanOut.get(n.id)||0) >= fanOutThreshold && fanOutThreshold > 0) s += 1;
      if ((fanIn.get(n.id)||0) <= fanInThreshold) s += 1;
    } else if (n.type === 'document') {
      if (n.filePath === 'README.md') s += 5;
      else if (depth === 0 && n.name.endsWith('.md')) s += 2;
    }
    if (s > 0) scored.push({ id: n.id, score: s, name: n.name, summary: n.summary });
  }
  const entryPointCandidates = scored.sort((a,b)=>b.score-a.score).slice(0,5);
  // BFS from top CODE entry candidate
  const codeEntry = entryPointCandidates.find(c => nodeById.get(c.id)?.type === 'file') || nodes.find(n=>n.type==='file');
  const adj = new Map();
  for (const e of edges) {
    if (e.type === 'imports' || e.type === 'calls') {
      if (!adj.has(e.source)) adj.set(e.source, []);
      adj.get(e.source).push(e.target);
    }
  }
  const depthMap = new Map([[codeEntry.id, 0]]);
  const order = [codeEntry.id];
  const queue = [codeEntry.id];
  while (queue.length) {
    const cur = queue.shift();
    for (const t of (adj.get(cur)||[])) {
      if (nodeById.has(t) && !depthMap.has(t)) {
        depthMap.set(t, depthMap.get(cur) + 1);
        order.push(t); queue.push(t);
      }
    }
  }
  const byDepth = {};
  for (const [id, d] of depthMap) (byDepth[d] = byDepth[d] || []).push(id);
  const nonCodeFiles = { documentation: [], infrastructure: [], data: [], config: [] };
  for (const n of nodes) {
    const rec = { id: n.id, name: n.name, summary: n.summary };
    if (n.type === 'document') nonCodeFiles.documentation.push(rec);
    else if (['service','pipeline','resource'].includes(n.type)) nonCodeFiles.infrastructure.push(rec);
    else if (['table','schema','endpoint'].includes(n.type)) nonCodeFiles.data.push(rec);
    else if (n.type === 'config') nonCodeFiles.config.push(rec);
  }
  // clusters: bidirectional pairs, expanded
  const pairKey = (a,b)=>[a,b].sort().join('|');
  const edgeSet = new Set(edges.map(e=>`${e.source}->${e.target}`));
  const parents = {}; // child -> set of parents (who points to it)
  for (const e of edges) (parents[e.target] = parents[e.target] || new Set()).add(e.source);
  const seen = new Set(); const clusters = [];
  const pairEdges = {};
  for (const e of edges) {
    if (edgeSet.has(`${e.target}->${e.source}`) && e.source < e.target) {
      const k = pairKey(e.source, e.target); pairEdges[k] = (pairEdges[k]||0) + 2;
      if (seen.has(k)) continue; seen.add(k);
      const cluster = new Set([e.source, e.target]);
      let grew = true;
      while (grew && cluster.size < 5) {
        grew = false;
        for (const n of nodes) {
          if (cluster.has(n.id)) continue;
          let links = 0;
          for (const m of cluster) {
            if (edgeSet.has(`${n.id}->${m}`) || edgeSet.has(`${m}->${n.id}`)) links++;
          }
          if (links >= 2) { cluster.add(n.id); grew = true; }
        }
      }
      let edgeCount = 0;
      const arr = [...cluster];
      for (let i=0;i<arr.length;i++) for (let j=0;j<arr.length;j++) if (i!==j && edgeSet.has(`${arr[i]}->${arr[j]}`)) edgeCount++;
      clusters.push({ nodes: arr, edgeCount });
    }
  }
  clusters.sort((a,b)=>b.edgeCount-a.edgeCount);
  const nodeSummaryIndex = {};
  for (const n of nodes) nodeSummaryIndex[n.id] = { name: n.name, type: n.type, summary: n.summary };
  const out = {
    scriptCompleted: true,
    entryPointCandidates,
    fanInRanking,
    fanOutRanking,
    bfsTraversal: { startNode: codeEntry.id, order, depthMap, byDepth },
    nonCodeFiles,
    clusters: clusters.slice(0, 10),
    layers: { count: layers.length, list: layers },
    nodeSummaryIndex,
    totalNodes: nodes.length,
    totalEdges: edges.length
  };
  fs.writeFileSync(outPath, JSON.stringify(out, null, 1));
  console.log('OK', nodes.length, 'nodes', edges.length, 'edges');
} catch (err) { console.error(err); process.exit(1); }
