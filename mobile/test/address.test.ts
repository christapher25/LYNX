// lib/address.ts: the API address typed on the sign-in screen. https:// always; http:// only in a development build and only for the
// three local hosts. Anything else is refused with a reason, never "fixed up".
import assert from "node:assert/strict";
import { test } from "node:test";

import { checkAddress } from "../lib/address.ts";

for (const dev of [true, false]) {
  test(`https is accepted (dev=${dev}) and the trailing slash dropped`, () => {
    assert.deepEqual(checkAddress("https://lynx.example.org/", dev), { ok: true, base: "https://lynx.example.org" });
    assert.deepEqual(checkAddress("  https://lynx.example.org:8443/api  ", dev), { ok: true, base: "https://lynx.example.org:8443/api" });
  });
}

for (const host of ["127.0.0.1", "localhost", "10.0.2.2"]) {
  test(`http://${host} is accepted in a development build`, () => {
    assert.deepEqual(checkAddress(`http://${host}:8000`, true), { ok: true, base: `http://${host}:8000` });
  });
  test(`http://${host} is refused in a release build`, () => {
    assert.deepEqual(checkAddress(`http://${host}:8000`, false), { ok: false, reason: "http_release" });
  });
}

for (const raw of ["http://192.168.1.5:8000", "http://lynx.example.org", "http://127.0.0.1.evil.example", "http://10.0.2.20"]) {
  test(`http to a non-local host is refused even in development: ${raw}`, () => {
    assert.deepEqual(checkAddress(raw, true), { ok: false, reason: "http_host" });
  });
}

for (const raw of ["", "   ", "lynx.example.org", "ftp://lynx.example.org", "file:///etc/passwd", "javascript:alert(1)", "https://", "not a url"]) {
  test(`not an address: ${JSON.stringify(raw)}`, () => {
    const r = checkAddress(raw, true);
    assert.equal(r.ok, false);
  });
}

for (const raw of ["https://user:pw@lynx.example.org", "https://lynx.example.org/?token=x", "https://lynx.example.org/#x"]) {
  test(`credentials, query or fragment are refused: ${raw}`, () => {
    assert.deepEqual(checkAddress(raw, true), { ok: false, reason: "extra_parts" });
  });
}

test("a very long address is refused", () => {
  assert.equal(checkAddress(`https://lynx.example.org/${"a".repeat(600)}`, true).ok, false);
});

test("a non-string is refused", () => {
  assert.equal(checkAddress(undefined as unknown as string, true).ok, false);
});
