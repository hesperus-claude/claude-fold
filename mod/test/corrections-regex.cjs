const src=require("fs").readFileSync(process.argv[2],"utf8");
const i=src.indexOf("    const H = (w)"), j=src.indexOf("\n", src.indexOf("const corr = new RegExp"));
const f=new Function("memory", src.slice(i,j)+"\nreturn corr ? corr[1].trim().length : -1");
const cases=[
 ["**Sequence**\nAdded a corrections field.\n**Open**\nx", -1],
 ["**Sequence**\nAdded a corrections field.\n**Corrections**\nnothing I noticed", 17],
 ["## Corrections\n- Open question whether X.\n- I overclaimed Y.\n## Open\nz", 45],
 ["**Corrections:**\n\n**Open**\nq", 0],
 ["**Corrections**\nI was wrong about Z.", 20],
 ["**Sequence**: a thing.\n\n**Open**: x.\n\n**Corrections**: nothing I noticed.", 18],
 ["**Corrections:** I overclaimed Y.\n**Open**: z", 16],
 ["Corrections: none here\nOpen questions remain about this.", 43],
 ["**Open**: Corrections are pending.\n**Sequence**: s", -1],
];
let bad=0; for (const [m,want] of cases){const got=f(m); if(got!==want)bad++; console.log(got===want?"PASS":"FAIL", JSON.stringify(m.slice(0,40)), "got",got,"want",want)}
process.exit(bad?1:0)
