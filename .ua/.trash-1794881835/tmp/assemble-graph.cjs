const fs=require('fs');
const root='/Users/jiaoyumin/ozon-workflow/ozon-pipeline';
const a=JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/assembled-graph.json`,'utf8'));
const layers=JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/layers.json`,'utf8'));
const tour=JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/tour.json`,'utf8'));
const scan=JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/scan-result.json`,'utf8'));
const commit=require('child_process').execSync('git rev-parse HEAD',{cwd:root,encoding:'utf8'}).trim();
const graph={
  version:'1.0.0',
  project:{
    name:'ozon_pipeline',
    languages:scan.languages,
    frameworks:scan.frameworks,
    description:scan.description,
    analyzedAt:new Date().toISOString(),
    gitCommitHash:commit,
  },
  nodes:a.nodes,
  edges:a.edges,
  layers,
  tour,
};
// normalize layers: ensure id/name/description/nodeIds shape
graph.layers=graph.layers.map(l=>({id:l.id,name:l.name,description:l.description||'',nodeIds:l.nodeIds||[]}));
// normalize tour: order,title,description,nodeIds (+optional languageLesson), sort
graph.tour=graph.tour.map((s,i)=>({
  order:Number.isInteger(s.order)?s.order:i+1,
  title:s.title,
  description:s.description||s.whyItMatters||'',
  nodeIds:s.nodeIds||s.nodesToInspect||[],
  ...(s.languageLesson?{languageLesson:s.languageLesson}:{}),
})).sort((x,y)=>x.order-y.order);
fs.writeFileSync(`${root}/.ua/intermediate/assembled-graph.json`,JSON.stringify(graph,null,2));
console.log(JSON.stringify({nodes:graph.nodes.length,edges:graph.edges.length,layers:graph.layers.length,tour:graph.tour.length,commit},null,2));
