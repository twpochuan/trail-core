// Standalone compiler facts from the Keelume architecture runner. See PROVENANCE.md.
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';

// Target and manifest paths passed to projectGraph are absolute.
export const ROOT = process.cwd();
export const hash = value => createHash('sha256').update(value).digest('hex');
export const fileHash = path => hash(readFileSync(path));
export const demand = (condition, message) => {if (!condition) throw Error('architecture incomplete: '+message);};

export function definitionOrigins(record) {
  demand(record.origin_schema===1&&Array.isArray(record.definitions),'missing/unsupported definition origin schema');
  demand(Number.isSafeInteger(record.definition_count)&&record.definition_count===record.definitions.length,'definition origin count mismatch');
  demand(Number.isSafeInteger(record.edge_count)&&record.edge_count===record.edges.length,'reference count mismatch');
  const definitions=new Map(),ids=new Set();
  for(const d of record.definitions) {
    demand(d&&Object.keys(d).sort().join(',')==='def_id,definition,kind,module,origin','malformed definition origin fields');
    demand(typeof d.def_id==='string'&&/^(0|[1-9][0-9]*)$/.test(d.def_id)&&!ids.has(d.def_id),'duplicate/malformed compiler definition identity');
    demand(typeof d.definition==='string'&&typeof d.module==='string'&&record.modules.includes(d.module)&&
      (d.definition===d.module||d.definition.startsWith(d.module+'::'))&&!definitions.has(d.definition),'duplicate/mismatched definition origin');
    demand(typeof d.kind==='string'&&d.kind.length>0&&['root','macro','ast-pass-test-harness','ast-pass-other','desugaring'].includes(d.origin),'unknown definition origin');
    if(d.origin==='ast-pass-test-harness')demand(record.test===true,'test-harness origin config mismatch');
    ids.add(d.def_id);definitions.set(d.definition,d);
  }
  for(const ref of record.edges) {
    demand(Object.keys(ref).sort().join(',')==='expanded,from,local,source,target,to'&&
      ['from','to','source','target'].every(k=>typeof ref[k]==='string'&&ref[k].length>0)&&
      typeof ref.expanded==='boolean'&&typeof ref.local==='boolean','malformed six-field reference');
    demand(definitions.get(ref.source)?.module===ref.from,`missing/mismatched source definition origin ${ref.source}`);
    if(ref.local)demand(definitions.get(ref.target)?.module===ref.to,`missing/mismatched target definition origin ${ref.target}`);
  }
  return definitions;
}

function decodeFacts(path,bytes) {
  const lines=bytes.toString('utf8').trimEnd().split('\n').map(line=>{
    const [kind,...fields]=line.split('\t');
    demand(fields.every(v=>/^(?:[a-f0-9]{2})*$/.test(v)),`malformed fact transport: ${path}`);
    return [kind,...fields.map(v=>Buffer.from(v,'hex').toString('utf8'))];
  });
  const all=kind=>lines.filter(l=>l[0]===kind).map(l=>l.slice(1));
  const one=kind=>{const rows=all(kind);demand(rows.length===1,`expected one ${kind} marker: ${path}`);return rows[0];};
  for(const [kind,count] of [['ORIGIN_SCHEMA',1],['DEFINITION_COUNT',1],['DEFINITION',5],['EDGE_COUNT',1],['EDGE',6],['CONFIG',3]])
    demand(all(kind).every(row=>row.length===count),`malformed ${kind} fact arity`);
  const count=kind=>{const row=one(kind);demand(/^(0|[1-9][0-9]*)$/.test(row[0]),`malformed ${kind}`);return Number(row[0]);};
  const originSchema=count('ORIGIN_SCHEMA'),definitionCount=count('DEFINITION_COUNT'),edgeCount=count('EDGE_COUNT');
  const [nonce,source,rules]=one('RUN'); const cwd=one('CWD')[0];const args=one('ARGS');
  const [debugAssertions,testMode,triple]=one('CONFIG');
  demand([debugAssertions,testMode].every(v=>['true','false'].includes(v)),'malformed compiler configuration boolean');
  const cfg=all('CFG').map(([key,value,present])=>{
    demand(key&&['true','false'].includes(present),'malformed compiler cfg fact');
    return [key,present==='true'?value:null];
  }).sort((a,b)=>JSON.stringify(a).localeCompare(JSON.stringify(b)));
  demand(cfg.length>0&&String(cfg.length)===one('CFG_COUNT')[0]&&new Set(cfg.map(c=>JSON.stringify(c))).size===cfg.length,'missing/duplicate compiler cfg facts');
  one('LATE_PASS_FINISHED');one('COMPILER_FINISHED');
  const nodes=all('NODE').map(r=>r[0]);demand(nodes.length>0,`empty module inventory: ${path}`);
  const cargo=Object.fromEntries(all('CARGO_ENV'));
  const value=flag=>args[args.indexOf(flag)+1];
  const inputs=new Map();
  for(const [p,...hashes] of [...all('SOURCE'),...all('INPUT')]) {
    const recorded=hashes.at(-1);
    demand(/^sha256=[a-f0-9]{64}$/.test(recorded),'missing compiler input digest: '+p);
    const digest=recorded.slice('sha256='.length);
    demand(!inputs.has(p)||inputs.get(p)===digest,'inconsistent compiler input digest: '+p);
    inputs.set(p,digest);
  }
  demand(inputs.size>0,`missing loaded inputs: ${path}`);
  const edges=all('EDGE').map(([from,to,source,target,expanded,local])=>{
    demand([expanded,local].every(v=>['true','false'].includes(v)),'malformed reference boolean');
    return {from,to,source,target,expanded:expanded==='true',local:local==='true'};
  });
  const result={path,nonce,source,rules,cwd,args,cargo,crate_name:value('--crate-name'),src:resolve(cwd,args.find(a=>a.endsWith('.rs'))),
    test:testMode==='true',debug_assertions:debugAssertions==='true',profile:debugAssertions==='true'?'debug':'release',
    triple,cfg,
    features:cfg.filter(([key])=>key==='feature').map(([,value])=>'feature='+JSON.stringify(value)).sort(),
    modules:nodes,edges,origin_schema:originSchema,definition_count:definitionCount,edge_count:edgeCount,
    definitions:all('DEFINITION').map(([def_id,definition,module,kind,origin])=>({def_id,definition,module,kind,origin})),
    inputs:[...inputs].map(([p,digest])=>({path:resolve(cwd,p),digest})),compiler_source_hashes:all('SOURCE'),
    environment_inputs:all('ENV_INPUT').map(([key,value,present])=>({key,value_hash:hash(value),present:present==='true'})),
    complete:true};
  definitionOrigins(result);
  return result;
}

function verifyLiveFacts(path,bytes) {
  const result=decodeFacts(path,bytes);
  for(const input of result.inputs)
    demand(fileHash(input.path)===input.digest,'compiler input digest mismatch: '+input.path);
  return result;
}

// Standalone runs own a fresh facts directory throughout acquisition and projection.
export const parseFacts = path => verifyLiveFacts(path,readFileSync(path));

export function targetKey(target){return `${target.package}/${target.kind}/${target.name}`;}
export function pairKey(target,test,profile){return `${targetKey(target)}/${test?'test':'normal'}/${profile}`;}
