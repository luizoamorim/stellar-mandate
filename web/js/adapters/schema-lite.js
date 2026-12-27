// Minimal JSON Schema (draft 2020-12) validator covering exactly the keywords
// used by mandate.testnet.feed/v1. Any other keyword makes validation fail
// closed, so a schema change cannot be silently half-checked.

const ANNOTATIONS = new Set(['$schema', '$id', 'title', 'description']);
const SUPPORTED = new Set([...ANNOTATIONS, 'type', 'const', 'enum', 'pattern', 'minimum', 'properties', 'required', 'additionalProperties', 'items', 'minItems', 'uniqueItems', 'anyOf']);

const typeOk = (t, v) => {
  switch (t) {
    case 'object': return v !== null && typeof v === 'object' && !Array.isArray(v);
    case 'array': return Array.isArray(v);
    case 'string': return typeof v === 'string';
    case 'integer': return typeof v === 'number' && Number.isInteger(v);
    case 'number': return typeof v === 'number' && Number.isFinite(v);
    case 'boolean': return typeof v === 'boolean';
    case 'null': return v === null;
    default: return false;
  }
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export function schemaProblems(value, schema, path = '$', out = []) {
  for (const k of Object.keys(schema)) if (!SUPPORTED.has(k)) { out.push(`${path}: unsupported schema keyword ${k}`); return out; }
  if (schema.anyOf) {
    if (!schema.anyOf.some(s => schemaProblems(value, s, path).length === 0)) out.push(`${path}: matches none of the allowed forms`);
    return out;
  }
  if (schema.type && !typeOk(schema.type, value)) { out.push(`${path}: expected ${schema.type}`); return out; }
  if ('const' in schema && !same(value, schema.const)) out.push(`${path}: must be ${JSON.stringify(schema.const)}`);
  if (schema.enum && !schema.enum.some(e => same(e, value))) out.push(`${path}: not an allowed value`);
  if (schema.pattern && typeof value === 'string' && !new RegExp(schema.pattern, 'u').test(value)) out.push(`${path}: does not match ${schema.pattern}`);
  if (schema.minimum !== undefined && typeof value === 'number' && value < schema.minimum) out.push(`${path}: below ${schema.minimum}`);
  if (typeOk('object', value) && (schema.properties || schema.required || 'additionalProperties' in schema)) {
    for (const r of schema.required || []) if (!(r in value)) out.push(`${path}: missing ${r}`);
    for (const [k, v] of Object.entries(value)) {
      if (schema.properties && k in schema.properties) schemaProblems(v, schema.properties[k], `${path}.${k}`, out);
      else if (schema.additionalProperties === false) out.push(`${path}: unexpected field ${k}`);
      else if (typeof schema.additionalProperties === 'object') schemaProblems(v, schema.additionalProperties, `${path}.${k}`, out);
    }
  }
  if (Array.isArray(value)) {
    if (schema.minItems !== undefined && value.length < schema.minItems) out.push(`${path}: fewer than ${schema.minItems} items`);
    if (schema.uniqueItems && new Set(value.map(v => JSON.stringify(v))).size !== value.length) out.push(`${path}: items must be unique`);
    if (schema.items) value.forEach((v, i) => schemaProblems(v, schema.items, `${path}[${i}]`, out));
  }
  return out;
}
