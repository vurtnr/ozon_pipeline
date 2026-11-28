const fs=require('fs');
const root='/Users/jiaoyumin/ozon-workflow/ozon-pipeline';
const g=JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/assembled-graph.json`,'utf8'));
const fileTypes=new Set(['file','config','document','service','pipeline','table','schema','resource','endpoint']);
const fileNodes=g.nodes.filter(n=>fileTypes.has(n.type)).map(n=>({id:n.id,type:n.type,name:n.name,filePath:n.filePath,summary:n.summary,tags:n.tags}));
const fileIds=new Set(fileNodes.map(n=>n.id));
const fileLevelEdges=g.edges.filter(e=>fileIds.has(e.source)&&fileIds.has(e.target));
fs.writeFileSync(`${root}/.ua/tmp/layers-input.json`,JSON.stringify({
  fileNodes,
  importEdges:fileLevelEdges.filter(e=>e.type==='imports'),
  allEdges:fileLevelEdges,
},null,2));
fs.writeFileSync(`${root}/.ua/tmp/tour-input.json`,JSON.stringify({
  nodes:fileNodes,
  edges:fileLevelEdges,
},null,2));
console.log('fileNodes',fileNodes.length,'fileLevelEdges',fileLevelEdges.length);
