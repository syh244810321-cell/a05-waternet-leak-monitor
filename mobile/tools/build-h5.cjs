const {spawnSync}=require('node:child_process');
const path=require('node:path');const fs=require('node:fs');
const root=path.resolve(__dirname,'..');
process.env.UNI_INPUT_DIR=path.join(root,'app');
const r=spawnSync(process.execPath,[path.join(root,'node_modules/@dcloudio/vite-plugin-uni/bin/uni.js'),'build'],{cwd:root,env:process.env,stdio:'inherit'});
if(r.status!==0)process.exit(r.status||1);
const out=path.join(root,'dist/build/h5');
fs.cpSync(path.join(root,'app/hybrid'),path.join(out,'hybrid'),{recursive:true});
fs.copyFileSync(path.join(root,'VERSION.json'),path.join(out,'version.json'));
