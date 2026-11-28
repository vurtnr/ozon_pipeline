const fs=require('fs');
const root='/Users/jiaoyumin/ozon-workflow/ozon-pipeline';
const batches=JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/batches.json`,'utf8')).batches;
const scan=JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/scan-result.json`,'utf8'));
const files=new Map(scan.files.map(f=>[f.path,f]));
let ok=true;
for (const b of batches) {
  const p=`${root}/.ua/intermediate/batch-${b.batchIndex}.json`;
  if (!fs.existsSync(p)) { console.log(`MISSING batch-${b.batchIndex}.json`); ok=false; continue; }
  const g=JSON.parse(fs.readFileSync(p,'utf8'));
  const ids=new Set(); let dup=0;
  for (const n of g.nodes) { if (ids.has(n.id)) dup++; ids.add(n.id); }
  const expected=new Set(b.files.map(f=>f.path));
  const covered=new Set(g.nodes.filter(n=>['file','config','document','service','pipeline','schema','resource','table','endpoint'].includes(n.type)).map(n=>n.filePath));
  const missing=[...expected].filter(f=>!covered.has(f));
  const importsExpected=Object.values(b.batchImportData||{}).reduce((a,v)=>a+v.length,0);
  const importsActual=g.edges.filter(e=>e.type==='imports').length;
  const badEdges=g.edges.filter(e=>!ids.has(e.source));
  console.log(`batch ${b.batchIndex}: nodes=${g.nodes.length} edges=${g.edges.length} dup=${dup} fileCoverage=${covered.size}/${expected.size} imports=${importsActual}/${importsExpected} badSrc=${badEdges.length}`);
  if (missing.length) { console.log('  MISSING FILES:', missing.join(', ')); ok=false; }
  if (dup) ok=false;
  if (importsActual!==importsExpected) { console.log('  IMPORT MISMATCH (merge will recover)'); }
  const bad=badEdges.map(e=>e.source).slice(0,3);
  if (badEdges.length) console.log('  BAD EDGE SOURCES:', bad.join(', '));
}
console.log(ok?'CHECK OK':'CHECK ISSUES');
