/**
 * One share card, then this process exits.
 * The Next.js server must not import next/og. Spawn this file with stdin JSON
 * `{ width, height, element }` and read a PNG from stdout.
 *
 * next/og is CommonJS and Node will not resolve the extensionless import.
 * createRequire is the same resolution the Next server uses.
 */
import { createRequire } from "node:module";

delete process.env.__NEXT_CACHE_COMPONENTS;
delete process.env.NEXT_RUNTIME;

const require = createRequire(import.meta.url);
const { ImageResponse } = require("next/og");
const React = require("react");

function revive(node) {
  if (node == null || typeof node === "string" || typeof node === "number") return node;
  if (Array.isArray(node)) return node.map(revive);
  const props = { ...node.props };
  const children = revive(props.children);
  delete props.children;
  if (node.key != null) props.key = node.key;
  const list = children == null ? [] : Array.isArray(children) ? children : [children];
  return React.createElement(node.type, props, ...list);
}

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const message = JSON.parse(Buffer.concat(chunks).toString("utf8"));
const element = revive(message.element);
const response = new ImageResponse(element, {
  width: message.width,
  height: message.height,
});
if (!response.ok || !response.body) {
  throw new Error(`Share card renderer status ${response.status}`);
}
const png = Buffer.from(await response.arrayBuffer());
if (png.length < 8 || png[0] !== 0x89 || png[1] !== 0x50 || png[2] !== 0x4e || png[3] !== 0x47) {
  throw new Error("Share card renderer did not produce a PNG");
}
await new Promise((resolve, reject) => {
  process.stdout.write(png, (error) => (error ? reject(error) : resolve()));
});
