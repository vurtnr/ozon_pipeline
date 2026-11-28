const fs = require('fs');
const { spawnSync } = require('child_process');
const root = '/Users/jiaoyumin/ozon-workflow/ozon-pipeline';
const batches = JSON.parse(fs.readFileSync(`${root}/.ua/intermediate/batches.json`, 'utf8')).batches;
const skill = '/Users/jiaoyumin/.agents/skills/understand';
for (const b of batches) {
  const input = {
    projectRoot: root,
    batchFiles: b.files.map(f => ({ path: f.path, language: f.language, sizeLines: f.sizeLines, fileCategory: f.fileCategory })),
    batchImportData: b.batchImportData || {},
  };
  const inPath = `${root}/.ua/tmp/ua-file-analyzer-input-${b.batchIndex}.json`;
  const outPath = `${root}/.ua/tmp/ua-file-extract-results-${b.batchIndex}.json`;
  fs.writeFileSync(inPath, JSON.stringify(input, null, 2));
  const r = spawnSync('node', [`${skill}/extract-structure.mjs`, inPath, outPath], { encoding: 'utf8' });
  if (r.status !== 0) { console.error(`batch ${b.batchIndex} FAILED`, r.stderr); process.exit(1); }
  const out = JSON.parse(fs.readFileSync(outPath, 'utf8'));
  console.log(`batch ${b.batchIndex}: analyzed=${out.filesAnalyzed} skipped=${out.filesSkipped.length} unreadable=${out.filesUnreadable.length} results=${out.results.length}`);
  if (out.filesUnreadable.length) console.log('  UNREADABLE', JSON.stringify(out.filesUnreadable));
}
