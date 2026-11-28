const fs=require("fs"),path=require("path");
const src=fs.readFileSync(process.argv[2],"utf8");
const a=src.indexOf("const CAPS_HEADER"), b=src.indexOf("\n", src.indexOf("const shownText"));
const m={exports:{}}; new Function("module", src.slice(a,b)+"\nmodule.exports={capsState,renderCaps}")(m);
const {capsState,renderCaps}=m.exports; let bad=0;
for (const f of process.argv.slice(3)) {
  const log=JSON.parse(fs.readFileSync(f)); const out=renderCaps(capsState(log));
  for (const type of ["agent_listing_delta","skill_listing"]) {
    const last=[...log].reverse().find(x=>x.type===type); if(!last) continue;
    const lines=last.text.split("\n").filter(l=>l.startsWith("- "));
    const miss=lines.filter(l=>!out.includes(l));
    console.log(path.basename(path.dirname(f)).slice(0,8), type, "lines", lines.length, "missing", miss.length, miss.slice(0,3).map(x=>x.slice(0,40)));
    bad+=miss.length;
  }
}
process.exit(bad?1:0);
