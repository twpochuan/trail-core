import { createHash } from "node:crypto";
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, resolve, relative, basename } from "node:path";
import { parseFacts, pairKey } from "./engine/facts.mjs";
import { projectGraph } from "./engine/ownership.mjs";
import { evaluateGraph, checkDeclarations } from "./engine/policy.mjs";

function requireFact(condition, reason) {
  if (!condition) throw new Error(reason);
}
const read = path => JSON.parse(readFileSync(path, "utf8"));
const save = (path, value) => writeFileSync(path, JSON.stringify(value, null, 2) + "\n");
const digest = path => createHash("sha256").update(readFileSync(path)).digest("hex");

function closure(layers, name, path = []) {
  requireFact(!path.includes(name), "cyclic dependency in the declared layer policy");
  requireFact(Object.hasOwn(layers, name), "missing layer policy for " + name);
  const result = new Set();
  for (const direct of layers[name]) {
    result.add(direct);
    for (const nested of closure(layers, direct, [...path, name])) result.add(nested);
  }
  return result;
}

function evaluate([rulePath, dest, role]) {
  requireFact(["candidate", "forbidden", "cycle"].includes(role), "unknown observation role");
  const policy = read(rulePath);
  const invocation = read(join(dest, "invocation.json"));
  requireFact(invocation.rules === digest(rulePath), "policy changed during compilation");
  const manifest = read(join(dest, "sources.json"));
  requireFact(invocation.source === digest(join(dest, "sources.json")), "unbound project source manifest");
  const metadata = read(join(dest, "metadata.json"));
  const classes = Object.fromEntries(Object.keys(policy.packages).map(name => [name, "production"]));
  const declarations = checkDeclarations({ packages: metadata.packages, classes, allowedPackages: policy.allowedPackages });
  requireFact(declarations.pass && declarations.violations.length === 0, "invalid Cargo dependency declarations");
  const factsDir = join(dest, "facts");
  const records = readdirSync(factsDir).filter(name => name.endsWith(".facts")).sort().map(
    name => parseFacts(join(factsDir, name))
  );
  const native = { compiler: { host: policy.tool.host }, targets: [], configurations: [],
                   cfg_sets: policy.profiles.map(profile => ({ id: profile, cfg: [...policy.commonCfg, ...policy.profileCfg[profile]].sort((a,b) => JSON.stringify(a).localeCompare(JSON.stringify(b))) })) };
  const forbiddenOwnerEdges = [];
  const production = [], consumed = new Set();
  for (const [pkg, specification] of Object.entries(policy.packages)) {
    const { kind, crate, layers } = specification;
    const directory = resolve(invocation.project, specification.directory);
    const cab = metadata.packages.find(p => p.name === pkg);
    requireFact(cab && cab.manifest_path === join(directory, "Cargo.toml"), "unknown Cargo package " + pkg);
    const exact = (name, src, profile) => {
      const hits = records.filter(r => r.src === src && r.crate_name === name && r.cargo.CARGO_PKG_NAME === pkg && r.profile === profile);
      requireFact(hits.length === 1, `expected one compiler record for ${pkg}/${name}/${profile}, got ${hits.length}`);
      const r = hits[0];
      requireFact(r.complete && r.nonce === invocation.nonce && r.rules === invocation.rules && r.source === invocation.source,
                  "incomplete or stale compiler record for " + pkg);
      requireFact(r.cargo.CARGO_MANIFEST_PATH === cab.manifest_path && r.cargo.CARGO_MANIFEST_DIR === directory &&
                  r.cargo.CARGO_PKG_VERSION === cab.version, "recorded package identity differs");
      requireFact(!r.test && r.debug_assertions === (profile === "debug") && r.triple === policy.tool.host &&
                  JSON.stringify(r.features) === JSON.stringify(policy.features), "unexpected native compiler profile");
      for (const input of r.inputs) {
        const key = relative(invocation.project, input.path);
        requireFact(Object.hasOwn(manifest, key) && input.digest === manifest[key],
                    "compiler input outside the bound source manifest: " + key);
      }
      consumed.add(r);
      return r;
    };
    const names = Object.keys(layers);
    const full = name => name ? crate + "::" + name.replaceAll(".", "::") : crate;
    const modules = names.map(full);
    const target = { id: pkg, kind, name: crate, crate_name: crate, package: pkg, package_version: cab.version,
      disposition: "analyze", src: join(directory, specification.entry), manifest: cab.manifest_path,
      modules: modules.map(module => ({ module, owner: module })),
      owners: modules.map(id => ({ id, prefix: id, class: "production", root_only: true })) };
    native.targets.push(target);
    for (const profile of policy.profiles) {
      const record = exact(crate, join(directory,specification.entry),profile);
      production.push(record);
      native.configurations.push({ id: pairKey(target,false,profile), target:pkg,
        required:true, cfg_set:profile, features:policy.features, debug_assertions:profile === "debug",modules });
    }
    for (const from of Object.keys(layers)) {
      const allow = closure(layers, from);
      for (const to of names) {
        if (to !== from && !allow.has(to)) forbiddenOwnerEdges.push({ from: full(from), to: full(to) });
      }
    }
  }
  const ownerPackages = new Map(native.targets.flatMap(t => t.owners.map(o => [o.id, t.package])));
  for (const [from, allowed] of Object.entries(policy.externalOwners)) {
    requireFact(ownerPackages.has(from) && allowed.every(to => ownerPackages.has(to)),
                "unknown external owner in policy: " + from);
    for (const [to, pkg] of ownerPackages) {
      if (pkg !== ownerPackages.get(from) && !allowed.includes(to)) {
        forbiddenOwnerEdges.push({from, to});
      }
    }
  }
  requireFact(records.length === consumed.size, "unclassified compiler invocation in the workspace");
  const observations = [];
  for (const profile of policy.profiles) {
    const configured = { ...native, configurations: native.configurations.filter(c => c.cfg_set === profile) };
    const selected = production.filter(record => record.profile === profile);
    const graph = projectGraph(selected, configured, { nonce: invocation.nonce, source: invocation.source,
                                                       rulesDigest: invocation.rules });
    const verdict = evaluateGraph({nodes:graph.nodes, edges:graph.edges, allowedPackages:policy.allowedPackages,
                                   forbiddenOwnerEdges});
    const observed = { profile, owners:graph.nodes, edges:graph.edges, result:verdict };
    save(join(dest, profile, "architecture.json"), observed);
    checkVerdict(role, verdict);
    observations.push(observed);
    console.log(role + " " + profile + ": " + graph.nodes.length + " owners, " + graph.edges.length +
                " edges, " + verdict.sccs.length + " cycles, " + verdict.violations.length + " violations");
  }
  save(join(dest, "architecture.json"), { source: invocation.source, policy: invocation.rules, profiles:observations,
    rawFacts: records.map(r => ({ name:basename(r.path), sha256:digest(r.path), profile:r.profile, crate:r.crate_name,
      package:r.cargo.CARGO_PKG_NAME, definitions:r.definition_count, references:r.edge_count })) });
}

function checkVerdict(role, verdict) {
  const keys = verdict.violations.map(v => v.key).sort();
  let expected = [];
  if (role === "forbidden") expected = ["forbidden-edge:trail::input>trail_store"];
  if (role === "cycle") expected = ["cycle-edge:trail_store::refs>trail_store::events",
    "cycle-edge:trail_store::events>trail_store::refs", "forbidden-edge:trail_store::events>trail_store::refs"];
  requireFact(verdict.pass === (role === "candidate") && JSON.stringify(keys) === JSON.stringify(expected.sort()),
              "unexpected policy verdict: " + keys.join(", "));
  const sccs = role === "cycle" ? [["trail_store::events", "trail_store::refs"]] : [];
  requireFact(JSON.stringify(verdict.sccs) === JSON.stringify(sccs), "unexpected cyclic component");
}

try {
  evaluate(process.argv.slice(2));
} catch (error) {
  console.error("Architecture evidence rejected: " + error.message);
  process.exitCode = 1;
}
