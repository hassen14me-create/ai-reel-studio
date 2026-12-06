import { test } from "node:test";
import assert from "node:assert/strict";
import { drawPng } from "../lib/draw-png.mjs";

const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47]), Buffer.alloc(20)]);
const serve = (routes) => async (method, p) => {
  const hit = routes[`${method} ${p}`] ?? routes[`${method} *`];
  if (!hit) throw new Error(`unexpected request ${method} ${p}`);
  return hit;
};

test("draw: a rendered design comes back as its PNG", async () => {
  const seen = [];
  const call = async (method, p, body) => {
    seen.push([method, p, body]);
    return method === "POST" ? { status: 201, body: { designId: "20261027-120000-abc123" } } : { status: 200, body: PNG };
  };
  const png = await drawPng(call, { size: "square", html: "<p>x</p>" });
  assert.equal(png, PNG);
  assert.deepEqual(seen, [["POST", "/design", { size: "square", html: "<p>x</p>" }], ["GET", "/design/20261027-120000-abc123/image", undefined]]);
});

test("draw: a failed render throws the real HTTP status and message, and never asks for an image", async () => {
  // the failure of the flaky run: the render hit its time limit and POST /design answered 400
  let asked = 0;
  const call = async (method) => {
    asked++;
    return { status: 400, body: { error: "the design took longer than 20 s to render; make it simpler" } };
  };
  await assert.rejects(drawPng(call, {}), /^Error: draw: POST \/design -> HTTP 400: the design took longer than 20 s to render; make it simpler$/);
  assert.equal(asked, 1, "no GET /design/undefined/image");
  // a 500 and a reply with no message
  await assert.rejects(drawPng(serve({ "POST *": { status: 500, body: { error: "internal error" } } }), {}), /HTTP 500: internal error/);
  await assert.rejects(drawPng(serve({ "POST *": { status: 502, body: {} } }), {}), /HTTP 502: \{\}/);
  // a 201 without a design id is not a design either
  await assert.rejects(drawPng(serve({ "POST *": { status: 201, body: {} } }), {}), /HTTP 201/);
});

test("draw: a missing or non-PNG image throws, with the status and message", async () => {
  const made = { "POST *": { status: 201, body: { designId: "d1" } } };
  await assert.rejects(drawPng(serve({ ...made, "GET /design/d1/image": { status: 404, body: { error: "design not found (or already cleaned up)" } } }), {}), /GET \/design\/d1\/image -> HTTP 404: design not found \(or already cleaned up\)/);
  await assert.rejects(drawPng(serve({ ...made, "GET /design/d1/image": { status: 200, body: Buffer.from("<html>") } }), {}), /HTTP 200 but the body is not a PNG/);
  await assert.rejects(drawPng(serve({ ...made, "GET /design/d1/image": { status: 200, body: { error: "x" } } }), {}), /not a PNG/);
});
